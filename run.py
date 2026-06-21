"""
run.py — CLI entry point for Property Alert.

Usage:
  python run.py                          # Run all scrapers now
  python run.py --sources 99acres nobroker  # Run specific scrapers only
  python run.py --schedule               # Start the daily scheduler (runs at time set in settings.yaml)
  python run.py --test-email             # Send a test email without scraping
"""
import argparse
import sys
import logging
from pathlib import Path

# Ensure the project root is on the path
sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    parser = argparse.ArgumentParser(description="Property Alert Tool")
    parser.add_argument(
        "--sources", nargs="+",
        choices=["99acres", "nobroker", "housing", "google_ad", "meta_ad"],
        default=None,
        help="Which scrapers to run (default: all)",
    )
    parser.add_argument("--schedule", action="store_true", help="Start daily scheduler")
    parser.add_argument("--test-email", action="store_true", help="Send a test email")
    args = parser.parse_args()

    if args.test_email:
        _test_email()
        return

    if args.schedule:
        _start_scheduler()
        return

    from src.main import run
    run(enabled_sources=args.sources)


def _test_email():
    from dotenv import load_dotenv
    import yaml, os
    from pathlib import Path

    base = Path(__file__).parent
    load_dotenv(base / ".env")

    with open(base / "config" / "preferences.yaml") as f:
        prefs = yaml.safe_load(f)
    with open(base / "config" / "settings.yaml") as f:
        settings = yaml.safe_load(f)

    from src.notifications.email_sender import GmailSender, build_email_html
    from src.models.property import Property, PropertyChange
    from datetime import datetime

    # Create two fake properties for the test email
    fake_changes = [
        PropertyChange(
            property=Property(
                source="99acres",
                source_id="TEST001",
                url="https://www.99acres.com",
                title="2 BHK Apartment in Majiwada",
                price_lakh=85.0,
                area_sqft=750,
                bhk=2,
                locality="Majiwada",
                city="Thane",
                property_type="ready_to_move",
                possession="Ready",
                developer="Test Developer",
            ),
            status="new",
        ),
        PropertyChange(
            property=Property(
                source="nobroker",
                source_id="TEST002",
                url="https://www.nobroker.in",
                title="3 BHK Flat in Panchpakhadi",
                price_lakh=120.0,
                area_sqft=1100,
                bhk=3,
                locality="Panchpakhadi",
                city="Thane",
                property_type="under_construction",
                possession="Dec 2026",
                developer="Sample Builders",
            ),
            status="price_drop",
            old_price_lakh=128.0,
        ),
    ]

    user_cfg = prefs.get("user", {})
    user_emails = user_cfg.get("emails") or ([user_cfg["email"]] if user_cfg.get("email") else [])
    gmail = GmailSender(settings)
    html = build_email_html(fake_changes, prefs)
    sent = gmail.send(user_emails, "TEST: Property Alert Email Preview", html)
    print("Test email sent!" if sent else "Failed to send test email. Check .env credentials.")


def _start_scheduler():
    import yaml, time
    from pathlib import Path
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger
    from src.main import run

    base = Path(__file__).parent
    with open(base / "config" / "settings.yaml") as f:
        settings = yaml.safe_load(f)

    run_at = settings.get("schedule", {}).get("run_at", "08:00")
    tz = settings.get("schedule", {}).get("timezone", "Asia/Kolkata")
    hour, minute = run_at.split(":")

    scheduler = BlockingScheduler(timezone=tz)
    scheduler.add_job(run, CronTrigger(hour=int(hour), minute=int(minute), timezone=tz))
    print(f"Scheduler started. Will run daily at {run_at} {tz}. Press Ctrl+C to stop.")
    try:
        scheduler.start()
    except KeyboardInterrupt:
        scheduler.shutdown()
        print("Scheduler stopped.")


if __name__ == "__main__":
    main()
