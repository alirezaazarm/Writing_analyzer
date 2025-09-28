from db import get_accounting, create_or_update_user, get_user_by_phone, db
from datetime import datetime
import json
import uuid

try:
    with open('app constant.json', 'r') as f:
        constants = json.load(f)
        pricing_plan = constants.get("pricing plan", {})
except (IOError, json.JSONDecodeError):
    pricing_plan = {}

def get_balance(phone):
    acc = get_accounting(phone)
    if acc and 'balance' in acc:
        return acc['balance']
    return 0

def charge_user(phone, credits):
    acc = get_accounting(phone)
    balance = acc['balance'] if acc and 'balance' in acc else 0
    if balance >= credits:
        updates = {'balance': balance - credits}
        free_trials = acc.get('free_trials', 0) if acc else 0
        if free_trials > 0 and credits > 0:
            updates['free_trials'] = free_trials - 1
        create_or_update_user(phone, updates)
        return True
    return False

def add_credits(phone, plan_name):
    credit_to_add = 0
    plan = pricing_plan.get(plan_name.lower())

    if plan:
        credit_to_add = int(plan["credit"]) + int(plan.get("bonus", 0))

    if credit_to_add > 0:
        acc = get_accounting(phone)
        balance = acc['balance'] if acc and 'balance' in acc else 0
        create_or_update_user(phone, {'balance': balance + credit_to_add})
        return plan_name
    return "Unknown Plan"

def reverse_credits(phone, amount):
    credit_to_reverse = 0
    for name, plan in pricing_plan.items():
        if str(plan["price"]) == str(amount):
            credit_to_reverse = int(plan["credit"]) + int(plan.get("bonus", 0))
            break

    if credit_to_reverse > 0:
        acc = get_accounting(phone)
        balance = acc.get('balance', 0)
        create_or_update_user(phone, {'balance': balance - credit_to_reverse})

def ensure_initial_trial_credits(phone, initial_credits=2):
    acc = get_accounting(phone)
    if not acc or not acc.get('trials_initialized'):
        current_balance = acc.get('balance', 0) if acc else 0
        if current_balance == 0:
            updates = {
                'balance': initial_credits,
                'trials_initialized': True,
                'free_trials': initial_credits,
            }
            create_or_update_user(phone, updates)
def add_payment(phone, amount, discount_applied, **kwargs):
    user = get_user_by_phone(phone)
    if not user:
        print(f"User with phone {phone} not found.")
        return None

    payment_id = str(uuid.uuid4())
    payment_record = {
        'payment_id': payment_id,
        'amount': amount,
        'status': 'initiated',
        'discount_applied': discount_applied,
        'timestamp': datetime.utcnow(),
        'ref_id': kwargs.get('ref_id'),
        'error': kwargs.get('error'),
        'discount_code': kwargs.get('discount_code')
    }

    payment_record = {k: v for k, v in payment_record.items() if v is not None}
    db.users.update_one(
        {'_id': user['_id']},
        {'$push': {'payment': payment_record}}
    )
    return payment_id

def update_payment(phone, payment_id, status, **kwargs):
    if not payment_id:
        return

    updates = {
        'payment.$[elem].status': status,
        'payment.$[elem].updated_at': datetime.utcnow()
    }
    if 'ref_id' in kwargs:
        updates['payment.$[elem].ref_id'] = kwargs.get('ref_id')
    if 'error' in kwargs:
        updates['payment.$[elem].error'] = kwargs.get('error')
    if kwargs.get('discount_applied') and kwargs.get('discount_code'):
        updates['payment.$[elem].discount_applied'] = True
        updates['payment.$[elem].discount_code'] = kwargs.get('discount_code')

    db.users.update_one(
        {'phone': phone, 'payment.payment_id': payment_id},
        {'$set': updates},
        array_filters=[{'elem.payment_id': payment_id}]
    )

def has_user_used_discount_code(phone, discount_code):
    """Check if user has already used this discount code by checking their payment history"""
    user = get_user_by_phone(phone)
    if not user:
        return False

    payment_history = user.get('payment', [])
    for payment in payment_history:
        # Check if payment was successful and used the same discount code
        if (payment.get('status') == 'successful' and
            payment.get('discount_applied') and
            payment.get('discount_code', '').upper() == discount_code.upper()):
            return True

    return False