#!/usr/bin/env python3
"""Pikafish UCI Bridge"""
import subprocess, sys, json, select, time, os

DIR = os.path.dirname(os.path.abspath(__file__))
ENG = os.path.join(DIR, "pikafish")

def run_uci(fen=None, depth=14, timeout=6):
    p = subprocess.Popen([ENG], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, bufsize=1)
    time.sleep(0.3)
    
    # uci
    p.stdin.write("uci\n"); p.stdin.flush()
    while True:
        l = p.stdout.readline().strip()
        if "uciok" in l: break
    
    p.stdin.write("isready\n"); p.stdin.flush()
    while True:
        l = p.stdout.readline().strip()
        if "readyok" in l: break
    
    if fen:
        p.stdin.write(f"position fen {fen}\n")
    else:
        p.stdin.write("position startpos\n")
    p.stdin.write(f"go depth {depth}\n")
    p.stdin.flush()
    
    best = ""
    while True:
        l = p.stdout.readline().strip()
        if "bestmove" in l:
            parts = l.split()
            if len(parts) >= 2 and parts[1] != "(none)":
                best = parts[1]
            break
    
    p.terminate()
    return best

if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1] == "ai":
        fen = sys.stdin.read().strip()
        fen = fen if fen and fen != "" else None
        best = run_uci(fen=fen, depth=14, timeout=6)
        print(json.dumps({"best": best}))
    else:
        best = run_uci(timeout=5)
        print(f"Best: {best}")
