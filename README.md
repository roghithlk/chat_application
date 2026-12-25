# Real-time chat app (FastAPI + WebSocket + SQLite)

## Run
    python -m venv venv
    venv\Scripts\activate          # Windows
    source venv/bin/activate       # Mac/Linux
    pip install -r requirements.txt
    uvicorn main:app --reload

Open http://127.0.0.1:8000 . Use a second browser or private window for a second user.

## Notes
- Groups are open: anyone can join by typing the name.
- Login tokens live in memory, so log in again after a server restart.
- Run one server process only (online users are kept in memory).

![alt text](image.png)


![alt text](image-1.png)