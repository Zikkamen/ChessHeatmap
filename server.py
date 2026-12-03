import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
import chess
import chess.engine

STOCKFISH_PATH = os.getenv("STOCKFISH_PATH", "stockfish")

app = FastAPI(title="Stockfish MultiPV Heatmap API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Tighten to your frontend origin in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    fen: str = Field(..., min_length=5)
    depth: int = Field(default=16, ge=1, le=30)
    multipv: int = Field(default=5, ge=1, le=20)


@app.get("/health")
def health():
    exists = os.path.exists(STOCKFISH_PATH) or any(
        os.access(os.path.join(p, STOCKFISH_PATH), os.X_OK)
        for p in os.environ.get("PATH", "").split(os.pathsep)
    )
    return {"status": "ok", "stockfish_available": exists, "stockfish_path": STOCKFISH_PATH}

@app.get("/", response_class=HTMLResponse)
def index():
    with open("ChessHeatmap.html") as fs:
        return fs.read()


@app.post("/analyze")
def analyze_position(req: AnalyzeRequest):
    try:
        board = chess.Board(req.fen)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid FEN: {exc}") from exc

    if board.is_game_over():
        return {"fen": board.fen(), "lines": []}

    try:
        with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
            info_list = engine.analyse(
                board,
                chess.engine.Limit(depth=req.depth),
                multipv=req.multipv,
            )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Stockfish binary not found at '{STOCKFISH_PATH}'. Set STOCKFISH_PATH env var.",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Engine error: {exc}") from exc

    if not isinstance(info_list, list):
        info_list = [info_list]

    lines = []
    for idx, entry in enumerate(info_list, start=1):
        pv_moves = entry.get("pv", [])
        temp_board = board.copy()
        uci_moves = []
        san_moves = []

        for move in pv_moves:
            if move in temp_board.legal_moves:
                uci_moves.append(move.uci())
                san_moves.append(temp_board.san(move))
                temp_board.push(move)

        score_obj = entry.get("score")
        pov_score = score_obj.pov(board.turn) if score_obj else None
        eval_info = None
        if pov_score is not None:
            if pov_score.is_mate():
                eval_info = {"type": "mate", "value": pov_score.mate()}
            else:
                eval_info = {"type": "cp", "value": pov_score.score()}

        lines.append({
            "multipv": entry.get("multipv", idx),
            "depth": entry.get("depth", req.depth),
            "eval": eval_info,
            "moves": uci_moves,
            "san": san_moves,
        })

    return {
        "fen": board.fen(),
        "lines": lines,
    }