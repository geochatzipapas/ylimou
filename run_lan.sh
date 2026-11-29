#!/usr/bin/env bash
# Εκκίνηση ώστε να ανοίγει και από κινητά/υπολογιστές στο ίδιο δίκτυο (για τα QR εγγραφής)
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Πρώτη εκκίνηση: εγκατάσταση βιβλιοθηκών..."
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q -r requirements.txt
(sleep 2; open http://127.0.0.1:5000 2>/dev/null || xdg-open http://127.0.0.1:5000 2>/dev/null) &
YLIMOU_HOST=0.0.0.0 .venv/bin/python app.py
