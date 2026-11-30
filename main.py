"""
Dental Appointment System - starts the FastAPI server.

    python main.py          ->  http://localhost:8000/docs
"""
import os

import uvicorn

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    print(f"\n  Dental Appointment API running at http://{host}:{port}/docs\n")
    uvicorn.run("api.app:app", host=host, port=port, reload=os.getenv("RELOAD", "false").lower() == "true")
