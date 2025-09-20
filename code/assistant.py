from openai import OpenAI
import json
import time
import logging
from config import (
    OPENAI_API_KEY,
    TASK_RESPONSE_ASSISTANT_KEY,
    COHERENCE_ASSISTANT_KEY,
    GRAMMAR_ASSISTANT_KEY,
    LEXICAL_ASSISTANT_KEY,
)

# Set up logging
logging.basicConfig(level=logging.ERROR)
logger = logging.getLogger(__name__)

client = OpenAI(api_key=OPENAI_API_KEY)

ASSISTANT_IDS = {
    'grammar': GRAMMAR_ASSISTANT_KEY,
    'lexical': LEXICAL_ASSISTANT_KEY,
    'coherence': COHERENCE_ASSISTANT_KEY,
    'task_response': TASK_RESPONSE_ASSISTANT_KEY,
}


def run_assistant_thread(assistant_id, essay):
    # Create a new thread
    thread = client.beta.threads.create()
    thread_id = thread.id
    # Add the essay as a message to the thread
    client.beta.threads.messages.create(
        thread_id=thread_id,
        role='user',
        content=essay
    )
    # Run the assistant on the thread
    run = client.beta.threads.runs.create(
        thread_id=thread_id,
        assistant_id=assistant_id
    )
    run_id = run.id
    # Poll for completion
    while True:
        run_status = client.beta.threads.runs.retrieve(
            thread_id=thread_id,
            run_id=run_id
        )
        if run_status.status == 'completed':
            break
        time.sleep(1)
    # Retrieve messages from the thread
    messages = client.beta.threads.messages.list(thread_id=thread_id)
    # Extract the assistant's response (assume first assistant message is the result)
    for message in messages.data:
        if message.role == 'assistant':
            # Extract text content from the assistant message
            text_parts = []
            for part in getattr(message, "content", []) or []:
                if getattr(part, "type", None) == "text" and hasattr(part, "text") and hasattr(part.text, "value"):
                    text_parts.append(part.text.value)
            full_text = "\n".join(text_parts).strip()
            if not full_text and hasattr(message, "content"):
                # Fallback: if SDK returns content as a plain string (older versions)
                try:
                    full_text = str(message.content)
                except Exception:
                    full_text = ""
            # Try to parse as JSON, fallback to raw text
            try:
                return json.loads(full_text)
            except Exception:
                return full_text
    return None

def analyze_essay(essay):
    """Run all four assistants using threads and return a dict of their results."""
    try:
        logger.info("Starting essay analysis with all assistants")
        results = {}
        for task, assistant_id in ASSISTANT_IDS.items():
            logger.info(f"Running {task} analysis with assistant {assistant_id}")
            result = run_assistant_thread(assistant_id, essay)
            results[task] = result
            logger.info(f"{task} analysis completed, result type: {type(result)}")
        
        logger.info(f"All analyses completed. Final results keys: {results.keys()}")
        return results
    except Exception as e:
        logger.error(f"Error in analyze_essay: {str(e)}")
        raise e


