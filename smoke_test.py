"""Phase 1 smoke test: verifies Hindsight retain/recall and a Groq chat call."""

import os
import sys
import time
from datetime import datetime, timezone

from dotenv import load_dotenv

REQUIRED_ENV = ("HINDSIGHT_URL", "HINDSIGHT_API_KEY", "GROQ_API_KEY")
HINDSIGHT_BANK = "smoke-test"
HINDSIGHT_CONTENT = "Priya at Acme said the price is too high."
HINDSIGHT_QUERY = "What did Priya object to?"
HINDSIGHT_DOC_ID = "smoke-test-priya-price"
GROQ_MODEL = "openai/gpt-oss-120b"


def check_env() -> None:
    load_dotenv()
    missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
    if missing:
        print(f"FAIL: missing required environment variable(s): {', '.join(missing)}")
        print("Create a .env file from .env.example and fill in the values.")
        sys.exit(1)


def test_hindsight() -> tuple[bool, str]:
    from hindsight_client import Hindsight

    url = os.environ["HINDSIGHT_URL"]
    key = os.environ["HINDSIGHT_API_KEY"]
    client = Hindsight(base_url=url, api_key=key, timeout=60.0)
    try:
        try:
            client.create_bank(bank_id=HINDSIGHT_BANK)
        except Exception:
            # Bank may already exist; retain/recall below are the real checks.
            pass

        retained = client.retain(
            bank_id=HINDSIGHT_BANK,
            content=HINDSIGHT_CONTENT,
            timestamp=datetime.now(timezone.utc).isoformat(),
            document_id=HINDSIGHT_DOC_ID,
        )
        if not getattr(retained, "success", True):
            return False, f"retain did not succeed: {retained}"

        results = []
        for attempt in range(1, 6):
            recalled = client.recall(bank_id=HINDSIGHT_BANK, query=HINDSIGHT_QUERY)
            results = list(recalled.results or [])
            if results:
                break
            print(f"  recall empty (attempt {attempt}/5), retrying...")
            time.sleep(2)

        if not results:
            return False, "recall returned no results after 5 attempts"

        return True, f"recalled {len(results)} memory item(s): {results[0].text!r}"
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        lowered = str(exc).lower()
        if "401" in lowered or "unauthor" in lowered or "invalid" in lowered and "key" in lowered:
            hint = "Check HINDSIGHT_API_KEY."
        elif "connect" in lowered or "resolve" in lowered or "timeout" in lowered or "network" in lowered:
            hint = "Check HINDSIGHT_URL (and network access)."
        else:
            hint = "Check HINDSIGHT_URL and HINDSIGHT_API_KEY."
        return False, f"{message} — {hint}"
    finally:
        try:
            client.close()
        except Exception:
            pass


def test_groq() -> tuple[bool, str]:
    from groq import Groq

    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    try:
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": "Reply with OK"}],
            max_tokens=64,
            temperature=0,
        )
        content = (response.choices[0].message.content or "").strip()
        if "OK" not in content.upper():
            return False, f"unexpected reply: {content!r}"
        return True, f"{GROQ_MODEL} replied {content!r}"
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        lowered = str(exc).lower()
        if "401" in lowered or "api key" in lowered or "authentication" in lowered or "invalid_api_key" in lowered:
            hint = "Check GROQ_API_KEY."
        elif "model" in lowered and ("not found" in lowered or "decommission" in lowered or "does not exist" in lowered):
            hint = f"Model {GROQ_MODEL} unavailable; check the model name/account."
        else:
            hint = "Check GROQ_API_KEY and network access."
        return False, f"{message} — {hint}"
    finally:
        try:
            client.close()
        except Exception:
            pass


def main() -> int:
    check_env()

    hindsight_ok, hindsight_msg = test_hindsight()
    groq_ok, groq_msg = test_groq()

    print(f"Hindsight: {'PASS' if hindsight_ok else 'FAIL'} — {hindsight_msg}")
    print(f"Groq:      {'PASS' if groq_ok else 'FAIL'} — {groq_msg}")

    return 0 if (hindsight_ok and groq_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
