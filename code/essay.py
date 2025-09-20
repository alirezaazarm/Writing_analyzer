from db import add_essay, get_essays_by_user
from assistant import analyze_essay
import logging

# Set up logging
logging.basicConfig(level=logging.ERROR)
logger = logging.getLogger(__name__)

def submit_essay(phone, essay_text):
    try:
        logger.info(f"Starting essay analysis for phone {phone}")
        analysis = analyze_essay(essay_text)
        logger.info(f"Analysis completed: {type(analysis)}")
        logger.info(f"Analysis keys: {analysis.keys() if isinstance(analysis, dict) else 'Not a dict'}")
        
        logger.info(f"Attempting to save essay to database for phone {phone}")
        add_essay(phone, essay_text, analysis)
        logger.info("Essay successfully saved to database")
        
        return analysis
    except Exception as e:
        logger.error(f"Error in submit_essay: {str(e)}")
        logger.error(f"Error type: {type(e)}")
        raise e

def get_user_essays(phone):
    try:
        logger.info(f"Retrieving essays for phone {phone}")
        essays = get_essays_by_user(phone)
        logger.info(f"Found {len(essays)} essays for phone {phone}")
        return essays
    except Exception as e:
        logger.error(f"Error retrieving essays: {str(e)}")
        return []
