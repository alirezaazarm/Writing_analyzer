from db import get_accounting, update_accounting

CREDIT_PRICE = 1000  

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
        # If user has free trials remaining, decrement one
        free_trials = acc.get('free_trials', 0) if acc else 0
        if free_trials > 0 and credits > 0:
            updates['free_trials'] = free_trials - 1
        update_accounting(phone, updates)
        return True
    return False

def add_credits(phone, credits):
    acc = get_accounting(phone)
    balance = acc['balance'] if acc and 'balance' in acc else 0
    update_accounting(phone, {'balance': balance + credits})

def ensure_initial_trial_credits(phone, initial_credits=2):
    """Grant initial trial credits on the user document if not already initialized.

    Idempotent via `trials_initialized` flag stored on the user model.
    """
    acc = get_accounting(phone)
    if not acc or not acc.get('trials_initialized'):
        current_balance = acc.get('balance', 0) if acc else 0
        # Only add credits if this is a brand-new user with zero balance
        new_balance = current_balance if current_balance > 0 else initial_credits
        updates = {
            'balance': new_balance,
            'trials_initialized': True,
            'free_trials': initial_credits,
        }
        update_accounting(phone, updates)