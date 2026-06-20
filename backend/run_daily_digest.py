#!/usr/bin/env python3
"""Standalone daily-digest runner — point a cron job at this once a day.

  0 8 * * *  cd /path/backend && python run_daily_digest.py

Sends each opted-in user their personalized digest (email now, WhatsApp stub).
"""
from app.db import engine
from app.digest_service import run_daily_digests
from sqlmodel import Session

if __name__ == "__main__":
    with Session(engine) as s:
        run_daily_digests(s)
