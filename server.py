"""FastAPI + WebSocket backend for QRQuiz Arena."""

from __future__ import annotations

import asyncio
import json
import secrets
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from qr_svg import generate_qr_png_bytes, generate_qr_svg

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
QUIZZES_FILE = BASE_DIR / "quizzes.json"

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

DEFAULT_QUIZZES: list[dict[str, Any]] = [
    {
        "id": "ai-edu-transport-15",
        "title": "AI in Education & Transportation",
        "category": "AI & Mobility",
        "description": "15 multiple-choice questions on AI in Education & Transportation (25s per question).",
        "questions": [
            {
                "prompt": "Duolingo's Birdbrain AI raised 30-day retention from 41% to 79% using which method?",
                "options": ["Genetic algorithms", "Half-life regression", "K-means clustering", "Bayesian networks"],
                "correct_index": 1,
                "time_limit": 25,
            },
            {
                "prompt": "Khan Academy's Khanmigo lifts lesson completion to 86% by doing what?",
                "options": [
                    "Asking Socratic guiding questions",
                    "Giving direct answers",
                    "Auto-translating lectures",
                    "Scanning faces for attendance",
                ],
                "correct_index": 0,
                "time_limit": 25,
            },
            {
                "prompt": "Which engine schedules review quizzes right before the Ebbinghaus forgetting curve?",
                "options": [
                    "Dynamic curriculum sequencing",
                    "Bayesian Knowledge Tracing",
                    "Spaced-repetition retention engine",
                    "OCR + NLP rubric clustering",
                ],
                "correct_index": 2,
                "time_limit": 25,
            },
            {
                "prompt": "Purdue's UniTime solver schedules 15,000+ university course sections in how long?",
                "options": ["4 minutes", "40 minutes", "1 hour", "14 minutes"],
                "correct_index": 3,
                "time_limit": 25,
            },
            {
                "prompt": "Which tools cut lecture transcription errors by 68% with searchable, time-stamped notes?",
                "options": ["Grammarly EDU", "OpenAI Whisper & Otter.ai", "Bhashini", "ArcFace"],
                "correct_index": 1,
                "time_limit": 25,
            },
            {
                "prompt": "Copy-pasting LLM solutions lowers independent coding retention by about how much?",
                "options": ["27%", "12%", "36%", "48%"],
                "correct_index": 0,
                "time_limit": 25,
            },
            {
                "prompt": "Which engineering fix protects minors' biometric data under India's DPDP Act?",
                "options": [
                    "Offline Edge SLMs",
                    "Socratic guardrails",
                    "70/30 Co-Pilot model",
                    "On-device biometrics with local encryption",
                ],
                "correct_index": 3,
                "time_limit": 25,
            },
            {
                "prompt": "Pittsburgh's SURTRAC decentralized AI cut intersection wait times by about how much?",
                "options": ["21%", "24%", "40%", "30%"],
                "correct_index": 2,
                "time_limit": 25,
            },
            {
                "prompt": "Bengaluru Traffic Police's ASTraM (7,000+ cameras + GPS) reduces Silk Board and ORR corridor delays by?",
                "options": ["14%", "24%", "34%", "44%"],
                "correct_index": 1,
                "time_limit": 25,
            },
            {
                "prompt": "Uber and Ola run dynamic bipartite graph matching of riders and drivers every how many seconds?",
                "options": ["3 seconds", "5 seconds", "30 seconds", "90 seconds"],
                "correct_index": 0,
                "time_limit": 25,
            },
            {
                "prompt": "Ola Maps & Krutrim, trained on Indian two-wheelers and autos, deliver what gain in rain cab matching?",
                "options": ["15% faster", "28% faster", "34% faster", "85% faster"],
                "correct_index": 2,
                "time_limit": 25,
            },
            {
                "prompt": "Waymo One's 150,000+ weekly driverless rides achieve what reduction in injury-causing crashes?",
                "options": ["31%", "50%", "94%", "85%"],
                "correct_index": 3,
                "time_limit": 25,
            },
            {
                "prompt": "IIT-Madras and iRAD highway blackspot AI cut pilot fatalities by about how much?",
                "options": ["31%", "40%", "50%", "70%"],
                "correct_index": 0,
                "time_limit": 25,
            },
            {
                "prompt": "Bengaluru commuters lose roughly how many hours annually to congestion?",
                "options": ["32 hours", "72 hours", "132+ hours", "232 hours"],
                "correct_index": 2,
                "time_limit": 25,
            },
            {
                "prompt": "Heavy monsoon rain, glare and unmarked lanes degrade optical cameras. Which fix addresses this?",
                "options": [
                    "Cloud GPS optimization",
                    "SAE tiers & Event Data Recorders",
                    "Edge plate blurring",
                    "4D radar + India Driving Dataset training",
                ],
                "correct_index": 3,
                "time_limit": 25,
            },
        ],
    },
]


class QuestionInput(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=240)
    options: list[str] = Field(..., min_length=2, max_length=4)
    correct_index: int = Field(..., ge=0, le=3)
    time_limit: int = Field(default=20, ge=5, le=90)


class QuizCreateInput(BaseModel):
    title: str = Field(..., min_length=2, max_length=80)
    category: str = Field(default="Custom", min_length=2, max_length=30)
    description: str = Field(default="", max_length=200)
    questions: list[QuestionInput] = Field(..., min_length=1, max_length=30)


class RoomCreateInput(BaseModel):
    quiz_id: str


@dataclass
class PlayerState:
    player_id: str
    name: str
    avatar: str
    score: int = 0
    streak: int = 0
    answers: dict[int, dict[str, Any]] = field(default_factory=dict)
    ws: WebSocket | None = None
    connected: bool = True


@dataclass
class RoomState:
    code: str
    host_token: str
    quiz: dict[str, Any]
    status: str = "lobby"  # lobby | question | reveal | finished
    current_q: int = -1
    question_started_at: float = 0.0
    question_deadline: float = 0.0
    players: dict[str, PlayerState] = field(default_factory=dict)
    host_ws: WebSocket | None = None
    timer_task: asyncio.Task[None] | None = None


def load_quizzes() -> list[dict[str, Any]]:
    if not QUIZZES_FILE.exists():
        QUIZZES_FILE.write_text(json.dumps(DEFAULT_QUIZZES, indent=2), encoding="utf-8")
        return list(DEFAULT_QUIZZES)
    try:
        data = json.loads(QUIZZES_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list) and data:
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return list(DEFAULT_QUIZZES)


def save_quizzes(quizzes: list[dict[str, Any]]) -> None:
    QUIZZES_FILE.write_text(json.dumps(quizzes, indent=2), encoding="utf-8")


def detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def generate_room_code(existing: set[str]) -> str:
    for _ in range(100):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if code not in existing:
            return code
    return secrets.token_hex(3).upper()


ROOMS: dict[str, RoomState] = {}

app = FastAPI(title="QRQuiz Arena")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def leaderboard_snapshot(room: RoomState, q_idx: int | None = None) -> list[dict[str, Any]]:
    ranked = sorted(
        room.players.values(),
        key=lambda p: (-p.score, -p.streak, p.name.lower()),
    )
    return [
        {
            "player_id": p.player_id,
            "name": p.name,
            "avatar": p.avatar,
            "score": p.score,
            "last_points": p.answers.get(q_idx, {}).get("points", 0) if q_idx is not None else 0,
            "streak": p.streak,
            "connected": p.connected,
            "rank": idx + 1,
        }
        for idx, p in enumerate(ranked)
    ]


def room_lobby_payload(room: RoomState) -> dict[str, Any]:
    return {
        "type": "lobby_update",
        "room_code": room.code,
        "status": room.status,
        "quiz_title": room.quiz["title"],
        "question_count": len(room.quiz["questions"]),
        "players": leaderboard_snapshot(room),
    }


async def safe_send(ws: WebSocket | None, payload: dict[str, Any]) -> None:
    if ws is None:
        return
    try:
        await ws.send_json(payload)
    except Exception:
        pass


async def broadcast_room(room: RoomState, payload: dict[str, Any]) -> None:
    await safe_send(room.host_ws, payload)
    tasks = [safe_send(p.ws, payload) for p in room.players.values() if p.connected and p.ws is not None]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _cancel_timer_task(room: RoomState) -> None:
    current_task = asyncio.current_task()
    if room.timer_task and not room.timer_task.done() and room.timer_task is not current_task:
        room.timer_task.cancel()
    room.timer_task = None


async def send_question(room: RoomState, q_idx: int) -> None:
    _cancel_timer_task(room)

    questions = room.quiz["questions"]
    if q_idx >= len(questions):
        await finish_quiz(room)
        return

    q = questions[q_idx]
    time_limit = int(q.get("time_limit", 20))
    now = time.time()
    room.status = "question"
    room.current_q = q_idx
    room.question_started_at = now
    room.question_deadline = now + time_limit

    payload = {
        "type": "question_start",
        "question_index": q_idx,
        "total_questions": len(questions),
        "prompt": q["prompt"],
        "options": q["options"],
        "time_limit": time_limit,
        "answered_count": 0,
        "total_players": sum(1 for p in room.players.values() if p.connected),
    }
    await broadcast_room(room, payload)

    async def auto_reveal() -> None:
        try:
            await asyncio.sleep(time_limit)
            if room.status == "question" and room.current_q == q_idx:
                await reveal_current_question(room)
        except asyncio.CancelledError:
            pass

    room.timer_task = asyncio.create_task(auto_reveal())


def _option_counts(room: RoomState, q_idx: int) -> list[int]:
    q = room.quiz["questions"][q_idx]
    counts = [0] * len(q["options"])
    for p in room.players.values():
        ans = p.answers.get(q_idx)
        if ans is not None:
            opt = ans["option_index"]
            if 0 <= opt < len(counts):
                counts[opt] += 1
    return counts


async def broadcast_reveal_state(room: RoomState) -> None:
    if room.current_q < 0:
        return
    q_idx = room.current_q
    q = room.quiz["questions"][q_idx]
    counts = _option_counts(room, q_idx)
    board = leaderboard_snapshot(room, q_idx)
    base_payload = {
        "type": "question_reveal",
        "question_index": q_idx,
        "total_questions": len(room.quiz["questions"]),
        "correct_index": q["correct_index"],
        "correct_answer": q["options"][q["correct_index"]],
        "option_counts": counts,
        "leaderboard": board,
        "is_last": q_idx >= len(room.quiz["questions"]) - 1,
    }
    await safe_send(room.host_ws, base_payload)

    rank_map = {item["player_id"]: item["rank"] for item in board}
    player_tasks = []
    for p in room.players.values():
        if not p.connected or p.ws is None:
            continue
        ans = p.answers.get(q_idx)
        personal = {
            **base_payload,
            "your_answer": ans,
            "your_score": p.score,
            "your_streak": p.streak,
            "your_rank": rank_map.get(p.player_id, 0),
        }
        player_tasks.append(safe_send(p.ws, personal))
    if player_tasks:
        await asyncio.gather(*player_tasks, return_exceptions=True)


async def reveal_current_question(room: RoomState) -> None:
    if room.status != "question" or room.current_q < 0:
        return
    _cancel_timer_task(room)
    room.status = "reveal"
    q_idx = room.current_q
    await broadcast_reveal_state(room)

    async def auto_advance() -> None:
        try:
            await asyncio.sleep(2)
            if room.status == "reveal" and room.current_q == q_idx:
                await send_question(room, q_idx + 1)
        except asyncio.CancelledError:
            pass

    room.timer_task = asyncio.create_task(auto_advance())


async def finish_quiz(room: RoomState) -> None:
    _cancel_timer_task(room)
    room.status = "finished"
    await broadcast_room(
        room,
        {
            "type": "quiz_finished",
            "quiz_title": room.quiz["title"],
            "leaderboard": leaderboard_snapshot(room),
        },
    )


@app.get("/")
async def index_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/server-info")
async def server_info() -> dict[str, Any]:
    return {"lan_ip": detect_lan_ip()}


@app.get("/api/qr")
async def qr_endpoint(text: str = Query(..., min_length=1, max_length=100)) -> Response:
    try:
        svg = generate_qr_svg(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/api/qr.png")
async def qr_png_endpoint(text: str = Query(..., min_length=1, max_length=100)) -> Response:
    try:
        png = generate_qr_png_bytes(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=png, media_type="image/png")


@app.get("/api/quizzes")
async def list_quizzes() -> dict[str, Any]:
    return {"quizzes": load_quizzes()}


@app.post("/api/quizzes")
async def create_quiz(body: QuizCreateInput) -> dict[str, Any]:
    for q in body.questions:
        if q.correct_index >= len(q.options):
            raise HTTPException(status_code=400, detail="correct_index out of range for options")

    quizzes = load_quizzes()
    new_quiz = {
        "id": f"custom-{secrets.token_hex(4)}",
        "title": body.title.strip(),
        "category": body.category.strip(),
        "description": body.description.strip() or "Custom host quiz",
        "questions": [q.model_dump() for q in body.questions],
    }
    quizzes.insert(0, new_quiz)
    save_quizzes(quizzes)
    return {"quiz": new_quiz}


@app.post("/api/rooms")
async def create_room(body: RoomCreateInput) -> dict[str, Any]:
    quizzes = load_quizzes()
    quiz = next((q for q in quizzes if q["id"] == body.quiz_id), None)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found")

    # Purge finished rooms so old sessions never linger
    for old_code in [k for k, r in ROOMS.items() if r.status == "finished"]:
        ROOMS.pop(old_code, None)

    code = generate_room_code(set(ROOMS.keys()))
    token = secrets.token_urlsafe(16)
    room = RoomState(code=code, host_token=token, quiz=quiz)
    ROOMS[code] = room
    return {
        "room_code": code,
        "host_token": token,
        "quiz": {
            "id": quiz["id"],
            "title": quiz["title"],
            "category": quiz["category"],
            "question_count": len(quiz["questions"]),
        },
    }


@app.get("/api/rooms/{code}")
async def get_room(code: str) -> dict[str, Any]:
    room = ROOMS.get(code.upper())
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return {
        "room_code": room.code,
        "status": room.status,
        "quiz_title": room.quiz["title"],
        "question_count": len(room.quiz["questions"]),
        "player_count": sum(1 for p in room.players.values() if p.connected),
    }


@app.websocket("/ws/host/{code}")
async def host_ws(websocket: WebSocket, code: str, token: str = Query(...)) -> None:
    room = ROOMS.get(code.upper())
    if room is None or not secrets.compare_digest(room.host_token, token):
        await websocket.close(code=4003)
        return

    await websocket.accept()
    room.host_ws = websocket
    await safe_send(websocket, room_lobby_payload(room))

    try:
        while True:
            msg = await websocket.receive_json()
            action = msg.get("action")
            if action == "start_quiz" and room.status == "lobby":
                await send_question(room, 0)
            elif action == "next_question" and room.status in ("reveal", "question"):
                await send_question(room, room.current_q + 1)
            elif action == "reveal_answer" and room.status == "question":
                await reveal_current_question(room)
            elif action == "end_quiz":
                await finish_quiz(room)
            elif action == "remove_player":
                target_id = msg.get("player_id")
                removed = room.players.pop(target_id, None) if isinstance(target_id, str) else None
                if removed is not None:
                    if removed.ws is not None:
                        await safe_send(
                            removed.ws,
                            {"type": "kicked", "message": "You were removed from the room by the host."},
                        )
                        try:
                            await removed.ws.close(code=4001)
                        except Exception:
                            pass
                    await broadcast_room(room, room_lobby_payload(room))
                    if room.status == "question" and room.current_q >= 0:
                        answered = sum(1 for p in room.players.values() if room.current_q in p.answers)
                        connected = sum(1 for p in room.players.values() if p.connected)
                        await broadcast_room(
                            room,
                            {
                                "type": "answer_count",
                                "question_index": room.current_q,
                                "answered_count": answered,
                                "total_players": connected,
                            },
                        )
                    elif room.status == "reveal":
                        await broadcast_reveal_state(room)
                    elif room.status == "finished":
                        await broadcast_room(
                            room,
                            {
                                "type": "quiz_finished",
                                "quiz_title": room.quiz["title"],
                                "leaderboard": leaderboard_snapshot(room),
                            },
                        )
    except WebSocketDisconnect:
        if room.host_ws is websocket:
            room.host_ws = None


@app.websocket("/ws/player/{code}")
async def player_ws(
    websocket: WebSocket,
    code: str,
    name: str = Query(..., min_length=1, max_length=24),
    avatar: str = Query(default="🦊", max_length=8),
    player_id: str | None = Query(default=None),
) -> None:
    room = ROOMS.get(code.upper())
    if room is None:
        await websocket.accept()
        await safe_send(websocket, {"type": "error", "message": "Room not found or expired."})
        await websocket.close(code=4004)
        return

    if player_id and player_id in room.players:
        player = room.players[player_id]
        player.ws = websocket
        player.connected = True
    else:
        clean_name = name.strip()[:24] or "Player"
        existing_names = {p.name.lower() for p in room.players.values()}
        if clean_name.lower() in existing_names:
            clean_name = f"{clean_name[:19]} #{len(room.players) + 1}"

        player_id = secrets.token_hex(6)
        player = PlayerState(
            player_id=player_id,
            name=clean_name,
            avatar=avatar or "🦊",
            ws=websocket,
            connected=True,
        )
        room.players[player_id] = player

    await websocket.accept()
    await safe_send(
        websocket,
        {
            "type": "joined",
            "player_id": player_id,
            "name": player.name,
            "avatar": player.avatar,
            "room_code": room.code,
            "quiz_title": room.quiz["title"],
            "status": room.status,
        },
    )
    await broadcast_room(room, room_lobby_payload(room))

    # If quiz is already on a question, sync player into current question
    if room.status == "question" and room.current_q >= 0:
        q = room.quiz["questions"][room.current_q]
        remaining = max(1, int(room.question_deadline - time.time()))
        existing_ans = player.answers.get(room.current_q)
        await safe_send(
            websocket,
            {
                "type": "question_start",
                "question_index": room.current_q,
                "total_questions": len(room.quiz["questions"]),
                "prompt": q["prompt"],
                "options": q["options"],
                "time_limit": remaining,
                "answered_count": sum(1 for p in room.players.values() if room.current_q in p.answers),
                "total_players": sum(1 for p in room.players.values() if p.connected),
                "already_answered": existing_ans is not None,
                "selected_option": existing_ans["option_index"] if existing_ans else None,
            },
        )
    elif room.status == "reveal" and room.current_q >= 0:
        q_idx = room.current_q
        q = room.quiz["questions"][q_idx]
        board = leaderboard_snapshot(room, q_idx)
        rank_map = {item["player_id"]: item["rank"] for item in board}
        await safe_send(
            websocket,
            {
                "type": "question_reveal",
                "question_index": q_idx,
                "total_questions": len(room.quiz["questions"]),
                "correct_index": q["correct_index"],
                "correct_answer": q["options"][q["correct_index"]],
                "option_counts": _option_counts(room, q_idx),
                "leaderboard": board,
                "is_last": q_idx >= len(room.quiz["questions"]) - 1,
                "your_answer": player.answers.get(q_idx),
                "your_score": player.score,
                "your_streak": player.streak,
                "your_rank": rank_map.get(player.player_id, 0),
            },
        )
    elif room.status == "finished":
        await safe_send(
            websocket,
            {
                "type": "quiz_finished",
                "quiz_title": room.quiz["title"],
                "leaderboard": leaderboard_snapshot(room),
            },
        )

    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("action") == "submit_answer" and room.status == "question":
                q_idx = msg.get("question_index")
                opt_idx = msg.get("option_index")
                if q_idx != room.current_q or q_idx in player.answers:
                    continue
                q = room.quiz["questions"][q_idx]
                if not isinstance(opt_idx, int) or not (0 <= opt_idx < len(q["options"])):
                    continue

                now = time.time()
                time_limit = max(1.0, float(q.get("time_limit", 20)))
                remaining = max(0.0, room.question_deadline - now)
                is_correct = opt_idx == q["correct_index"]

                points = 0
                if is_correct:
                    speed_bonus = round(500 * (remaining / time_limit))
                    player.streak += 1
                    streak_bonus = min(player.streak - 1, 4) * 100
                    points = 1000 + speed_bonus + streak_bonus
                    player.score += points
                else:
                    player.streak = 0

                player.answers[q_idx] = {
                    "option_index": opt_idx,
                    "is_correct": is_correct,
                    "points": points,
                    "elapsed": round(now - room.question_started_at, 2),
                }

                await safe_send(
                    websocket,
                    {
                        "type": "answer_ack",
                        "question_index": q_idx,
                        "option_index": opt_idx,
                    },
                )

                answered = sum(1 for p in room.players.values() if q_idx in p.answers)
                connected = sum(1 for p in room.players.values() if p.connected)
                await broadcast_room(
                    room,
                    {
                        "type": "answer_count",
                        "question_index": q_idx,
                        "answered_count": answered,
                        "total_players": connected,
                    },
                )
    except WebSocketDisconnect:
        player.connected = False
        player.ws = None
        if room.status == "lobby":
            room.players.pop(player_id, None)
        await broadcast_room(room, room_lobby_payload(room))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
