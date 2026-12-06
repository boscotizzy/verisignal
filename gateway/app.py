"""FastAPI REST + MCP JSON-RPC gateway exposing VeriSignal subnet consensus."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


class McpRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: str | int | None = 1
    method: str
    params: dict[str, Any] = {}


def create_gateway_app(state_file: str | None = None) -> FastAPI:
    resolved_state = state_file or os.getenv("VERISIGNAL_STATE_FILE", "/tmp/verisignal-consensus-state.json")
    app = FastAPI(title="VeriSignal Agent Gateway", version="0.1.0")

    def _load_state() -> dict[str, Any]:
        p = Path(resolved_state)
        if not p.exists():
            raise HTTPException(status_code=503, detail="Consensus state not yet published by validator")
        return json.loads(p.read_text(encoding="utf-8"))

    @app.get("/v1/health")
    def health() -> dict[str, Any]:
        p = Path(resolved_state)
        return {
            "status": "ok",
            "state_available": p.exists(),
            "state_file": str(p),
        }

    @app.get("/v1/consensus")
    def get_consensus() -> dict[str, Any]:
        return _load_state()

    @app.get("/v1/consensus/{asset}")
    def get_asset_consensus(asset: str) -> dict[str, Any]:
        state = _load_state()
        for sig in state.get("signals", []):
            if sig["asset"].lower() == asset.lower():
                return {
                    "round_id": state["round_id"],
                    "timestamp_utc": state["timestamp_utc"],
                    "netuid": state["netuid"],
                    "signal": sig,
                }
        raise HTTPException(status_code=404, detail=f"Asset {asset} not found")

    @app.get("/v1/miners")
    def get_miners() -> dict[str, Any]:
        state = _load_state()
        return {
            "round_id": state["round_id"],
            "netuid": state["netuid"],
            "miners": state.get("miner_scores", []),
        }

    @app.post("/mcp")
    def mcp_endpoint(req: McpRequest) -> dict[str, Any]:
        if req.method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "verisignal-mcp", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }
        if req.method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "tools": [
                        {
                            "name": "get_risk_consensus",
                            "description": "Fetch calibrated DeFi and token risk probabilities from VeriSignal subnet consensus.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "asset": {"type": "string", "description": "Optional asset ticker such as BTC-PERP or USDC-USD"}
                                },
                            },
                        },
                        {
                            "name": "list_miner_scores",
                            "description": "Fetch current proper-scoring weights and anti-Sybil metrics for VeriSignal miners.",
                            "inputSchema": {"type": "object", "properties": {}},
                        },
                    ]
                },
            }
        if req.method == "tools/call":
            tool_name = req.params.get("name")
            args = req.params.get("arguments") or {}
            state = _load_state()
            if tool_name == "get_risk_consensus":
                asset = args.get("asset")
                if asset:
                    matches = [s for s in state.get("signals", []) if s["asset"].lower() == str(asset).lower()]
                    payload = {"round_id": state["round_id"], "signals": matches}
                else:
                    payload = {"round_id": state["round_id"], "signals": state.get("signals", [])}
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
                }
            if tool_name == "list_miner_scores":
                payload = {"round_id": state["round_id"], "miners": state.get("miner_scores", [])}
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
                }
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "error": {"code": -32601, "message": f"Unsupported method: {req.method}"},
        }

    return app


app = create_gateway_app()
