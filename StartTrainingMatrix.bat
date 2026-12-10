@echo off
title Training Matrix Server
echo ===================================================
echo   Starting Training Matrix Server Web Application...
echo ===================================================
if not exist training_matrix.db (
    echo Database not found. Initializing and seeding from seed_data.csv...
    python seed_loader.py
)
echo Starting Flask Server on http://localhost:5000
echo Press Ctrl+C to stop the server.
python app.py
pause
