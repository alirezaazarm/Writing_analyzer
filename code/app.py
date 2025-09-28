import os
import json
import uuid
import threading
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from markupsafe import escape, Markup
import requests
from auth import send_SMS_verification_code
from assistant import analyze_essay, ASSISTANT_IDS
from db import get_user_by_phone, get_essay_by_id, add_essay, get_essays_by_user, create_or_update_user, add_feedback
from accounting import get_balance, charge_user, ensure_initial_trial_credits, add_payment, update_payment, add_credits, has_user_used_discount_code
from config import  ZARINPAL_MERCHANT_ID, ZARINPAL_GATEWAY_URL, ZARINPAL_REQUEST_URL, ZARINPAL_VERIFY_URL
import logging

logging.basicConfig(
    filename='app.log',
    level=logging.WARNING,
    format='%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
)

log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

# --- Flask App Initialization ---
app = Flask(__name__, template_folder="templates")
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'dev-secret-key-for-production')

# --- Load App Constants ---
try:
    with open('app constant.json', 'r', encoding='utf-8') as f:
        app_constants = json.load(f)
        pricing_plan = app_constants.get("pricing plan", {})
        contact_links = app_constants.get("contact links", {})
        discount_info = app_constants.get("discount", {})
        faq_items = app_constants.get("faq", {})
except (IOError, json.JSONDecodeError):
    pricing_plan = {}
    contact_links = {}
    discount_info = {}
    faq_items = {}

# --- Background Job Management for Essay Analysis ---
ANALYSIS_JOBS = {}
ANALYSIS_LOCK = threading.Lock()

def run_analysis_background(job_id, app_context):
    with app_context:
        with ANALYSIS_LOCK:
            job_data = ANALYSIS_JOBS[job_id]
            phone = job_data['phone']
            essay_text = job_data['essay_text']

        def progress_callback(task_name, error=False):
            with ANALYSIS_LOCK:
                if not error:
                    ANALYSIS_JOBS[job_id]['progress'].append(task_name)

        try:
            analysis_results = analyze_essay(essay_text, progress_callback)
            all_successful = all(
                isinstance(analysis_results.get(key), dict) and not analysis_results[key].get('error')
                for key in ASSISTANT_IDS.keys()
            )

            if all_successful:
                charge_user(phone, 1)
                new_essay_id = add_essay(phone, essay_text, analysis_results)
                with ANALYSIS_LOCK:
                    ANALYSIS_JOBS[job_id]['status'] = 'complete'
                    ANALYSIS_JOBS[job_id]['result_essay_id'] = str(new_essay_id)
            else:
                app.logger.error(f"Incomplete analysis for job {job_id}: {analysis_results}")
                with ANALYSIS_LOCK:
                    ANALYSIS_JOBS[job_id]['status'] = 'failed'
        except Exception as e:
            app.logger.error(f"Background analysis for job {job_id} failed catastrophically: {e}")
            with ANALYSIS_LOCK:
                ANALYSIS_JOBS[job_id]['status'] = 'failed'


@app.route('/', methods=['GET', 'POST'])
def landing():
    if request.method == 'POST':
        if 'phone' in request.form:
            phone = request.form.get('phone')
            if not phone or not phone.isdigit() or len(phone) != 11 or not phone.startswith('09'):
                flash('Please enter a valid phone number.', 'error')
                return render_template('landing.html', step='phone', pricing_plans=pricing_plan)

            code = send_SMS_verification_code(phone)
            if code:
                session['pending_phone'] = phone
                session['sms_code'] = str(code)
                flash('Verification code sent! Please enter it below.', 'success')
                return render_template('landing.html', step='code', pricing_plans=pricing_plan)
            else:
                flash('Failed to send code. Please try again.', 'error')
                return render_template('landing.html', step='phone', pricing_plans=pricing_plan)

        elif 'code' in request.form:
            code_input = request.form.get('code')
            if 'sms_code' not in session or 'pending_phone' not in session:
                 flash('Your session has expired. Please enter your phone number again.', 'error')
                 return render_template('landing.html', step='phone', pricing_plans=pricing_plan)

            if code_input == session.get('sms_code'):
                phone = session.get('pending_phone')
                session['authenticated'] = True
                session['phone'] = phone
                session.pop('sms_code', None)
                session.pop('pending_phone', None)

                user = get_user_by_phone(phone)
                if not user or not user.get('first_name'):
                    return redirect(url_for('complete_profile'))

                return redirect(url_for('dashboard'))
            else:
                flash('Invalid verification code. Please try again.', 'error')
                return render_template('landing.html', step='code', pricing_plans=pricing_plan)

    if session.get('sms_code') and session.get('pending_phone'):
        return render_template('landing.html', step='code', pricing_plans=pricing_plan)
    return render_template('landing.html', step='phone', pricing_plans=pricing_plan)


@app.route('/complete-profile', methods=['GET', 'POST'])
def complete_profile():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        if not first_name:
            flash('Please enter your name.', 'error')
            return render_template('complete_profile.html')

        create_or_update_user(phone, {'first_name': first_name})
        ensure_initial_trial_credits(phone)

        flash(f'Welcome, {first_name}! You have been granted 2 free trial credits.', 'success')
        return redirect(url_for('dashboard'))

    return render_template('complete_profile.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been successfully logged out.', 'success')
    return redirect(url_for('landing'))


# --- Account, Billing, and Payment Routes ---

@app.route('/profile')
def profile():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))

    user = get_user_by_phone(phone)
    if not user:
        flash("User not found. Please log in again.", 'error')
        session.clear()
        return redirect(url_for('landing'))

    if not pricing_plan:
        flash("Could not load pricing plans. Please contact support.", 'error')

    billing_history = sorted(user.get('payment', []), key=lambda x: x['timestamp'], reverse=True)
    balance = user.get('balance')
    free_trials = user.get('free_trials')

    return render_template(
        'profile.html',
        user=user,
        pricing_plans=pricing_plan,
        billing_history=billing_history,
        contact_links=contact_links,
        balance=balance,
        free_trials=free_trials
    )


@app.route('/submit-feedback', methods=['POST'])
def submit_feedback():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))

    feedback_message = request.form.get('feedback', '').strip()
    if len(feedback_message) < 5:
        flash('Feedback must be at least 5 characters long.', 'error')
        return redirect(url_for('profile'))

    try:
        add_feedback(phone, feedback_message)
        flash('Thank you for your feedback!', 'success')
    except Exception as e:
        app.logger.error(f"Error submitting feedback for {phone}: {e}")
        flash('An error occurred while submitting feedback.', 'error')

    return redirect(url_for('profile'))


@app.route('/verify-discount', methods=['POST'])
def verify_discount():
    phone = session.get('phone')
    if not phone:
        return jsonify({'valid': False, 'message': 'Authentication required.'}), 401

    code_input = request.json.get('code')
    price = request.json.get('price')

    # Check if user has already used this discount code
    if has_user_used_discount_code(phone, code_input):
        return jsonify({'valid': False, 'message': 'You have already used this discount code.'}), 400

    valid_code = discount_info.get("code", "").upper()
    percentage = discount_info.get("percentage")

    if valid_code and isinstance(percentage, (int, float)) and code_input and code_input.upper() == valid_code:
        discount_multiplier = 1 - (percentage / 100)
        discounted_price = int(price) * discount_multiplier
        return jsonify({'valid': True, 'new_price': int(discounted_price)})

    return jsonify({'valid': False, 'message': 'Invalid discount code.'}), 400

@app.route("/pay", methods=['POST'])
def pay():
    phone = session.get('phone')
    if not phone:
        flash("Your session has expired. Please log in again.", "error")
        return redirect(url_for('landing'))

    user = get_user_by_phone(phone)
    if not user:
        flash("Your session is invalid or the user was not found. Please log in again.", "error")
        session.clear()
        return redirect(url_for('landing'))

    plan_name = request.form.get("plan_name")
    plan = pricing_plan.get(plan_name.lower())

    if not plan:
        flash("Invalid plan selected.", "error")
        return redirect(url_for("profile"))

    final_amount = plan['price']
    discount_applied = request.form.get("discount_applied") == 'true'
    discount_code = request.form.get("discount_code")

    # Validate discount code usage again before processing payment
    if discount_applied and discount_code:
        if has_user_used_discount_code(phone, discount_code):
            flash("You have already used this discount code.", "error")
            return redirect(url_for("profile"))

    if discount_applied:
        percentage = discount_info.get("percentage")
        if percentage and isinstance(percentage, (int, float)):
            discount_multiplier = 1 - (percentage / 100)
            final_amount = int(final_amount * discount_multiplier)

    applied_discount_code = discount_code.upper() if discount_applied and discount_code else None

    # Pass discount information to add_payment function
    payment_id = add_payment(
        phone,
        final_amount,
        discount_applied,
        discount_code=applied_discount_code
    )
    if not payment_id:
        flash("An unexpected error occurred while initiating payment.", "error")
        return redirect(url_for('profile'))

    session['payment_info'] = {
        'payment_id': payment_id,
        'amount': final_amount,
        'plan_name': plan_name,
        'discount_applied': discount_applied,
        'discount_code': applied_discount_code
    }

    payload = {
        "merchant_id": ZARINPAL_MERCHANT_ID,
        "amount": int(float(final_amount)) * 10,
        "callback_url": url_for('verify', _external=True),
        "description": f"Purchase of {plan_name} plan by user {phone}",
    }

    try:
        response = requests.post(ZARINPAL_REQUEST_URL, json=payload, timeout=10)
        response.raise_for_status()
        data = response.json()
    except requests.exceptions.RequestException as e:
        app.logger.error(f"Zarinpal request failed: {e}")
        flash("Payment gateway is currently unavailable. Please try again later.", "error")
        update_payment(phone, payment_id, 'failed', error=str(e))
        return redirect(url_for('profile'))

    if "data" in data and data.get("data", {}).get("authority"):
        authority = data["data"]["authority"]
        session['payment_authority'] = authority
        return redirect(ZARINPAL_GATEWAY_URL + authority)
    else:
        error_message = data.get("errors", {}).get("message", "Unknown error creating payment.")
        flash(f"Payment Error: {error_message}", "error")
        update_payment(phone, payment_id, 'failed', error=str(error_message))
        return redirect(url_for('profile'))

@app.route("/verify")
def verify():
    phone = session.get('phone')
    payment_info = session.get('payment_info')
    authority = request.args.get("Authority")
    status = request.args.get("Status")

    payment_id = payment_info.get('payment_id') if payment_info else None

    if not phone or not payment_info or not authority or not payment_id:
        flash("Payment verification failed due to an expired session.", "error")
        return redirect(url_for('profile'))

    if status != "OK":
        update_payment(phone, payment_id, 'cancelled')
        flash("Payment was cancelled.", "info")
        session.pop('payment_info', None)
        session.pop('payment_authority', None)
        return redirect(url_for('profile'))

    payload = {
        "merchant_id": ZARINPAL_MERCHANT_ID,
        "amount": int(float(payment_info['amount'])) * 10,
        "authority": authority
    }

    try:
        response = requests.post(ZARINPAL_VERIFY_URL, json=payload, timeout=10)
        response.raise_for_status()
        data = response.json()
    except requests.exceptions.RequestException as e:
        app.logger.error(f"Zarinpal verification failed: {e}")
        flash("Could not verify payment. Please contact support if you were charged.", "error")
        update_payment(phone, payment_id, 'failed', error=f"Verification request failed: {e}")
        return redirect(url_for('profile'))

    if "data" in data and data.get("data", {}).get("code") == 100:
        add_credits(phone, payment_info['plan_name'])

        update_payment(
            phone,
            payment_id,
            'successful',
            ref_id=data["data"].get("ref_id"),
            discount_applied=payment_info.get('discount_applied', False),
            discount_code=payment_info.get('discount_code')
        )

        flash("Payment successful! Your credits have been added.", "success")

    else:
        error_data = data.get("errors", "Payment verification failed.")
        error_message = ""

        if isinstance(error_data, dict):
            error_message = error_data.get("message", "Payment failed.")
        elif isinstance(error_data, list) and error_data:
            error_message = str(error_data[0])
        else:
            error_message = str(error_data)

        update_payment(phone, payment_id, 'failed', error=error_message)
        flash(f"Payment Failed: {error_message}", "error")

    session.pop('payment_info', None)
    session.pop('payment_authority', None)
    return redirect(url_for('profile'))


@app.route('/dashboard')
def dashboard():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))
    user_doc = get_user_by_phone(str(phone))

    if not user_doc or not user_doc.get('first_name'):
        return redirect(url_for('complete_profile'))

    first = user_doc.get('first_name', 'User')
    balance = get_balance(phone)
    essays = []
    try:
        essays = sorted(get_essays_by_user(phone), key=lambda e: e.get('created_at'))
        for essay in essays:
            analysis = essay.get('analysis', {})
            for key in ['grammar', 'lexical', 'coherence', 'task_response']:
                if key not in analysis:
                    analysis[key] = {'band_score': None, 'justification': '', 'strengths': [], 'errors_and_corrections': []}
            essay['analysis'] = analysis
    except Exception as e:
        app.logger.error(f"Error getting essays for dashboard: {e}")

    criteria = ["task_response", "coherence", "lexical", "grammar"]
    essay_labels, essay_ids = [], []
    band_scores = {c: [] for c in criteria}
    error_counts = {c: [] for c in criteria}
    overall_band_scores, overall_error_counts = [], []
    writings_for_selector = []

    for idx, essay in enumerate(essays):
        label = f"Essay {idx + 1}"
        essay_id = str(essay.get("_id"))
        essay_labels.append(label)
        essay_ids.append(essay_id)
        writings_for_selector.append({"id": essay_id, "label": label})

        total_score, total_errors, count = 0, 0, 0
        for c in criteria:
            score = essay["analysis"].get(c, {}).get("band_score")
            band_scores[c].append(score)
            errors = len(essay["analysis"].get(c, {}).get("errors_and_corrections", []))
            error_counts[c].append(errors)
            if score is not None:
                total_score += float(score)
                count += 1
            total_errors += errors
        overall_band_scores.append(round(total_score / count, 2) if count else None)
        overall_error_counts.append(total_errors)

    valid_scores = [s for s in overall_band_scores if s is not None]
    if valid_scores:
        average_score = round(sum(valid_scores) / len(valid_scores), 1)
    else:
        average_score = "N/A"

    return render_template(
        "dashboard.html",
        first=first,
        balance=balance,
        essay_labels=essay_labels,
        essay_ids=essay_ids,
        band_scores=band_scores,
        error_counts=error_counts,
        overall_band_scores=overall_band_scores,
        overall_error_counts=overall_error_counts,
        num_essays=len(essays),
        writings_for_selector=writings_for_selector,
        average_score=average_score
    )


@app.route('/writing')
def writing():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))
    essays = get_essays_by_user(phone)
    if not essays:
        flash('Submit your first essay to get started!', 'info')
        return redirect(url_for('new_essay'))
    latest_essay = sorted(essays, key=lambda e: e.get('created_at'), reverse=True)[0]
    return redirect(url_for('view_essay', essay_id=str(latest_essay['_id'])))


@app.route('/writing/new')
def new_essay():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))
    user = get_user_by_phone(phone)
    balance = user.get('balance')
    return render_template('new_writing.html', credits=balance)


@app.route('/writing/analyze', methods=['POST'])
def analyze():
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))

    essay_text = request.form.get('essay_content', '').strip()
    if len(essay_text) < 100:
        flash('Please enter a valid essay of at least 100 characters.', 'error')
        return redirect(url_for('new_essay'))

    user = get_user_by_phone(phone)
    credits = user.get('balance')

    if credits == 0:
        flash('You do not have enough credits to analyze a new essay.', 'error')
        return redirect(url_for('profile'))

    job_id = str(uuid.uuid4())
    session['analysis_job_id'] = job_id
    with ANALYSIS_LOCK:
        ANALYSIS_JOBS[job_id] = {
            'status': 'queued', 'phone': phone, 'essay_text': essay_text,
            'progress': [], 'result_essay_id': None
        }
    return redirect(url_for('analyzing'))


@app.route('/writing/analyzing')
def analyzing():
    job_id = session.get('analysis_job_id')
    if not job_id or job_id not in ANALYSIS_JOBS:
        flash('No active analysis job found. Please submit your essay again.', 'error')
        return redirect(url_for('new_essay'))

    with ANALYSIS_LOCK:
        if ANALYSIS_JOBS[job_id]['status'] == 'queued':
            ANALYSIS_JOBS[job_id]['status'] = 'running'
            thread = threading.Thread(target=run_analysis_background, args=(job_id, app.app_context()))
            thread.daemon = True
            thread.start()

    return render_template('analyzing.html')


@app.route('/writing/analysis_status')
def analysis_status():
    job_id = session.get('analysis_job_id')
    if not job_id:
        return jsonify({'status': 'error', 'message': 'No job ID in session'}), 404

    with ANALYSIS_LOCK:
        job = ANALYSIS_JOBS.get(job_id)

    if not job:
        return jsonify({'status': 'error', 'message': 'Job not found'}), 404

    result_url = None
    if job['status'] == 'complete':
        essay_id = job.get('result_essay_id')
        if essay_id:
            result_url = url_for('view_essay', essay_id=essay_id)

    return jsonify({
        'status': job['status'],
        'progress': job['progress'],
        'result_url': result_url
    })


@app.route('/writing/<essay_id>')
def view_essay(essay_id):
    phone = session.get('phone')
    if not phone:
        return redirect(url_for('landing'))

    essay = get_essay_by_id(essay_id, phone)
    if not essay:
        flash('Essay not found or you do not have permission to view it.', 'error')
        return redirect(url_for('dashboard'))

    all_essays = sorted(get_essays_by_user(phone), key=lambda e: e.get('created_at'))

    current_essay_number = 0
    for i, e in enumerate(all_essays):
        if str(e['_id']) == essay_id:
            current_essay_number = i + 1
            break

    analysis = essay.get('analysis', {})
    feedback_items, highlights = [], []
    strength_count, error_count = 1, 1
    criterion_map = {'grammar': 'gr', 'lexical': 'lr', 'coherence': 'cc', 'task_response': 'ta'}

    for key, details in analysis.items():
        short_code = criterion_map.get(key, 'all')
        for strength in details.get('strengths', []):
            hid = f"strength-{strength_count}"
            reason = strength.get('reason', '')
            feedback_items.append({'id': hid, 'type': 'strength', 'criterion': short_code, 'title': strength.get('reason', 'Strength'), 'details': reason})
            if strength.get('quote'):
                highlights.append({'id': hid, 'text': strength['quote'], 'type': 'strength', 'criterion': short_code, 'popup_text': reason})
            strength_count += 1
        for error in details.get('errors_and_corrections', []):
            hid = f"error-{error_count}"
            issue = error.get('issue', 'Suggestion')
            correction = error.get('correction', '')
            details_text = f"Correction: \"{correction}\""
            popup_text = f"{issue}: \"{correction}\""
            feedback_items.append({'id': hid, 'type': 'error', 'criterion': short_code, 'title': issue, 'details': details_text})
            if error.get('error'):
                highlights.append({'id': hid, 'text': error['error'], 'type': 'error', 'criterion': short_code, 'popup_text': popup_text})
            error_count += 1

    essay_text = essay.get('essay_text', '')
    highlighted_essay_html = str(Markup('<br>').join(escape(line) for line in essay_text.split('\n')))

    return render_template(
        "writing.html",
        all_essays=all_essays,
        current_essay_id=essay_id,
        current_essay_number=current_essay_number,
        analysis=analysis,
        feedback_items=feedback_items,
        highlighted_essay_html=highlighted_essay_html,
        essay_text=essay_text,
        all_highlights_json=json.dumps(highlights)
    )

@app.route('/support')
def support():
    return render_template('support.html', faq=faq_items, contact_links=contact_links)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8503, debug=True)