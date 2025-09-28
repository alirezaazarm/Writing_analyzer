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
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError

# Set up logging
logging.basicConfig(
    filename='assist.log',
    level=logging.WARNING,
    format='%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
)
logging.basicConfig(level=logging.ERROR)
logger = logging.getLogger(__name__)

client = OpenAI(api_key=OPENAI_API_KEY)

ASSISTANT_IDS = {
    'grammar': GRAMMAR_ASSISTANT_KEY,
    'lexical': LEXICAL_ASSISTANT_KEY,
    'coherence': COHERENCE_ASSISTANT_KEY,
    'task_response': TASK_RESPONSE_ASSISTANT_KEY,
}


def run_assistant_thread(assistant_id, essay, timeout=60):
    """
    Runs a single assistant thread with a specified timeout.
    """
    start_time = time.time()
    thread = client.beta.threads.create()
    thread_id = thread.id

    client.beta.threads.messages.create(
        thread_id=thread_id,
        role='user',
        content=essay
    )

    run = client.beta.threads.runs.create(
        thread_id=thread_id,
        assistant_id=assistant_id
    )
    run_id = run.id

    while time.time() - start_time < timeout:
        run_status = client.beta.threads.runs.retrieve(
            thread_id=thread_id,
            run_id=run_id
        )
        if run_status.status == 'completed':
            messages = client.beta.threads.messages.list(thread_id=thread_id)
            for message in messages.data:
                if message.role == 'assistant':
                    text_parts = []
                    for part in getattr(message, "content", []) or []:
                        if getattr(part, "type", None) == "text" and hasattr(part, "text") and hasattr(part.text, "value"):
                            text_parts.append(part.text.value)
                    full_text = "\n".join(text_parts).strip()
                    try:
                        return json.loads(full_text)
                    except json.JSONDecodeError:
                        logger.error(f"Failed to parse JSON from assistant {assistant_id}: {full_text}")
                        return {"error": "Invalid JSON response from assistant."}
            return None
        elif run_status.status in ['failed', 'cancelled', 'expired']:
            raise Exception(f"Run for assistant {assistant_id} failed with status: {run_status.status}")
        time.sleep(1)

    raise TimeoutError(f"Analysis with assistant {assistant_id} timed out after {timeout} seconds.")


def run_assistant_with_retry(assistant_id, essay, task_name, retries=2, timeout=60):
    """
    A wrapper to run an assistant with retry logic.
    """
    last_exception = None
    for attempt in range(retries + 1):
        try:
            logger.info(f"Running {task_name} analysis, attempt {attempt + 1}/{retries + 1}")
            return run_assistant_thread(assistant_id, essay, timeout)
        except Exception as e:
            logger.error(f"Attempt {attempt + 1} for {task_name} failed: {e}")
            last_exception = e
            time.sleep(2)  # Wait for 2 seconds before retrying
    raise last_exception if last_exception else Exception(f"Failed {task_name} analysis after {retries + 1} attempts.")


def analyze_essay(essay, progress_callback=None):
    """
    Run all four assistants in parallel using a thread pool, with retry logic,
    and report progress using a callback.
    """
    results = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        future_to_task = {
            executor.submit(run_assistant_with_retry, assistant_id, essay, task): task
            for task, assistant_id in ASSISTANT_IDS.items()
        }
        for future in as_completed(future_to_task):
            task = future_to_task[future]
            try:
                result = future.result()
                results[task] = result
                if progress_callback:
                    progress_callback(task, error=False)
            except Exception as exc:
                logger.error(f"{task} analysis generated an exception after all retries: {exc}")
                results[task] = {'error': str(exc)}
                if progress_callback:
                    progress_callback(task, error=True)

    logger.info(f"All analyses completed. Final results keys: {results.keys()}")
    return results