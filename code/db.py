from pymongo import MongoClient
from config import MONGO_URI
import logging
from datetime import datetime
from bson import ObjectId

# Set up logging
logging.basicConfig(
    filename='db.log',
    level=logging.WARNING,
    format='%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
)
logging.basicConfig(level=logging.ERROR)
logger = logging.getLogger(__name__)

client = MongoClient(MONGO_URI)
db = client['writing_analyzer']

users_col = db['users']
essays_col = db['essays']

# ----------------------
# User model (keyed by phone)
# ----------------------

def get_user_by_phone(phone: str):
    """Fetch a user document by phone number."""
    return users_col.find_one({'phone': str(phone)})


def create_or_update_user(phone: str, user_data: dict):
    """Create or update a user using phone number as the unique identifier."""
    data = dict(user_data or {})
    data['phone'] = str(phone)
    users_col.update_one({'phone': str(phone)}, {'$set': data}, upsert=True)


def add_feedback(phone: str, feedback_message: str):
    """Adds a feedback message to the user's document."""
    feedback_entry = {
        "message": feedback_message,
        "timestamp": datetime.utcnow()
    }
    users_col.update_one(
        {'phone': str(phone)},
        {'$push': {'feedback': feedback_entry}}
    )


def get_user_feedback(phone: str):
    """Retrieves all feedback messages for a user."""
    user = get_user_by_phone(phone)
    if not user:
        return []
    return user.get('feedback', [])


def initialize_user_feedback_field(phone: str):
    """Ensures the feedback field exists for a user (initializes as empty array if not present)."""
    users_col.update_one(
        {'phone': str(phone)},
        {'$setOnInsert': {'feedback': []}},
        upsert=True
    )

def add_payment(phone:str, payment_amount:int, status:str, discount=False):
    """Adds a payment to the user's document."""
    payment_query = {
        "amount": payment_amount,
        "status": status,
        "discount":discount,
        "timestamp": datetime.utcnow()
    }
    users_col.update_one(
        {'phone': str(phone)},
        {'$push': {'payment': payment_query}}
    )

# ----------------------
# Essays (linked by phone)
# ----------------------

def get_essay_by_id(essay_id: str, phone: str):
    """Fetch a single essay by its ID, ensuring it belongs to the user."""
    try:
        if not ObjectId.is_valid(essay_id):
            logger.warning(f"Invalid ObjectId format: {essay_id}")
            return None
        return essays_col.find_one({'_id': ObjectId(essay_id), 'phone': str(phone)})
    except Exception as e:
        logger.error(f"Database error in get_essay_by_id: {str(e)}")
        return None

def get_essays_by_user(phone: str):
    try:
        logger.info(f"Querying database for essays by phone {phone}")
        essays = list(essays_col.find({'phone': str(phone)}))
        logger.info(f"Database query returned {len(essays)} essays")
        return essays
    except Exception as e:
        logger.error(f"Database error in get_essays_by_user: {str(e)}")
        raise e

def add_essay(phone: str, essay_text: str, analysis: dict):
    try:
        logger.info(f"Preparing to insert essay for phone {phone}")
        logger.info(f"Essay text length: {len(essay_text)}")
        logger.info(f"Analysis type: {type(analysis)}")

        # Ensure analysis is a dictionary
        if not isinstance(analysis, dict):
            logger.warning(f"Analysis is not a dict, converting: {analysis}")
            analysis = {}

        essay_document = {
            'phone': str(phone),
            'essay_text': essay_text,
            'analysis': {
                'grammar': analysis.get('grammar', {}),
                'lexical': analysis.get('lexical', {}),
                'coherence': analysis.get('coherence', {}),
                'task_response': analysis.get('task_response', {}),
            },
            'created_at': datetime.utcnow()
        }

        logger.info(f"Essay document prepared: {essay_document.keys()}")
        result = essays_col.insert_one(essay_document)
        logger.info(f"Essay inserted successfully with ID: {result.inserted_id}")
        return result.inserted_id  # Return the ID of the new essay

    except Exception as e:
        logger.error(f"Database error in add_essay: {str(e)}")
        logger.error(f"Error type: {type(e)}")
        raise e


# ----------------------
# Helpers / schema
# ----------------------

def get_empty_essay_analysis_schema():
    """Return the schema structure for an empty essay analysis (for documentation or validation)."""
    return {
        'grammar': {},
        'lexical': {},
        'coherence': {},
        'task_response': {},
    }


# ----------------------
# Accounting stored on user document
# ----------------------

def get_accounting(phone: str):
    """Return a lightweight accounting view from the user document.

    This keeps accounting data on the user model while maintaining the
    existing function contract used by other modules.
    """
    user = get_user_by_phone(phone)
    if not user:
        return None
    return {
        'phone': str(phone),
        'balance': user.get('balance', 0),
        'trials_initialized': user.get('trials_initialized', False),
        'free_trials': user.get('free_trials', 0),
    }


def mark_discount_as_used(phone: str, code: str):
    users_col.update_one(
        {'phone': str(phone)},
        {'$addToSet': {'used_discount_codes': code}}
    )