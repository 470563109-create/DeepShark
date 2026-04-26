"""
中国象棋 - 直接在终端下的棋
=============================
用法: python3 中国象棋.py

- 棋盘实时显示，用字母标出棋子
- 用鼠标点击选棋+走棋
- 内置 Fairy-Stockfish AI 自动算最佳走法
- 按 1-9 列号走棋（和QQ大厅一样）
"""

import subprocess, select, time, re, sys, os
from typing import Dict, List, Optional, Tuple

# ============================================================
# 棋盘定义
# ============================================================

# 🀄️ 棋子 Unicode 符号
PIECES = {
    # 红方（大写）
    'R': '车', 'N': '马', 'B': '相', 'A': '仕', 'K': '帅', 'C': '炮', 'P': '兵',
    # 黑方（小写）
    'r': '车', 'n': '马', 'b': '象', 'a': '士', 'k': '将', 'c': '砲', 'p': '卒',
    '.': '　'
}

# 初始局面（标准 9×10 中国象棋 FEN）
INITIAL_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w"

def fen_to_board(fen: str) -> List[List[str]]:
    """FEN → 9×10 棋盘数组"""
    board = []
    parts = fen.split()
    rows = parts[0].split('/')
    for row in rows:
        r = []
        for c in row:
            if c.isdigit():
                r.extend(['.'] * int(c))
            else:
                r.append(c)
        board.append(r)
    return board  # 行0=黑方底线, 行9=红方底线

def board_to_fen(board: List[List[str]], turn: str = 'w') -> str:
    """棋盘数组 → FEN"""
    rows = []
    for row in board:
        r = ''
        dots = 0
        for cell in row:
            if cell == '.':
                dots += 1
            else:
                if dots > 0:
                    r += str(dots)
                    dots = 0
                r += cell
        if dots > 0:
            r += str(dots)
        rows.append(r)
    return '/'.join(rows) + f' {turn}'

def print_board(board: List[List[str]], highlights: List[Tuple[int,int]] = None, 
                cursor: Tuple[int,int] = None, last_move: str = ""):
    """漂亮打印棋盘"""
    highlights = highlights or []
    
    # 列标
    print(f"\n   　 一  二  三  四  五  六  七  八  九")
    
    row_names = ["０","１","２","３","４","５","６","７","８","９"]
    
    for r in range(10):
        line = f" {row_names[r]} "
        for c in range(9):
            p = board[r][c]
            sym = PIECES.get(p, '　')
            
            if (r, c) == cursor:
                line += f"[{sym}]"
            elif (r, c) in highlights:
                line += f"({sym})"
            elif p == '.':
                line += " 　 "
            elif p.isupper():
                line += f" 红{sym[0]}"
            else:
                line += f" 黑{sym[0]}"
        
        # 行号注释
        if r == 0:
            line += "   ← 黑方"
        elif r == 9:
            line += "   ← 红方"
        elif r == 4:
            line += "  楚河　　汉界"
        
        print(line)
    
    if last_move:
        print(f"\n  上一步: {last_move}")
    print()


# ============================================================
# 着法生成 (简化版，只用于界面交互)
# ============================================================

def get_piece_name(p: str) -> str:
    return {'R':'帅','N':'马','B':'相','A':'仕','K':'帅','C':'炮','P':'兵',
            'r':'将','n':'马','b':'象','a':'士','k':'将','c':'炮','p':'卒'}.get(p, '?')

def is_red(p: str) -> bool:
    return p.isupper()

def find_legal_moves(board: List[List[str]], r: int, c: int) -> List[Tuple[int,int]]:
    """查找棋子的所有合法着法（简化 - 只检查基本规则）"""
    p = board[r][c]
    if p == '.':
        return []
    
    red = p.isupper()
    moves = []
    
    # 方向: 红方向上(行号减小), 黑方向下(行号增大)
    forward = -1 if red else 1
    
    for dr, dc in [(0,1),(0,-1),(1,0),(-1,0)]:
        nr, nc = r + dr, c + dc
        if 0 <= nr < 10 and 0 <= nc < 9:
            target = board[nr][nc]
            # 不能吃自己
            if target != '.':
                if red == target.isupper():
                    continue
            
            # 简化：不检查蹩马腿、塞象眼等复杂规则
            # 但排除明显的非法走法
            
            # 兵/卒
            if p.lower() == 'p':
                if dr != 0 and dc != 0:
                    continue  # 只能直走
                if dr != 0 and abs(nr - r) > 1:
                    continue  # 一步一格
                if dr == forward and dc == 0:
                    pass  # 前進 OK
                elif dr == 0:
                    # 平移需要在过河后
                    if red and r < 5: continue  # 红方未过河
                    if not red and r > 4: continue  # 黑方未过河
                else:
                    continue  # 后退不行
        
            moves.append((nr, nc))
    
    # 马 - 走日
    if p.lower() == 'n':
        for dr, dc in [(2,1),(2,-1),(-2,1),(-2,-1),(1,2),(1,-2),(-1,2),(-1,-2)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 10 and 0 <= nc < 9:
                target = board[nr][nc]
                if target != '.' and red == target.isupper():
                    continue
                moves.append((nr, nc))
    
    # 象/相 - 走田
    if p.lower() == 'b':
        for dr, dc in [(2,2),(2,-2),(-2,2),(-2,-2)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 10 and 0 <= nc < 9:
                if red and nr < 5: continue  # 红象不过河
                if not red and nr > 4: continue  # 黑象不过河
                target = board[nr][nc]
                if target != '.' and red == target.isupper():
                    continue
                moves.append((nr, nc))
    
    # 士/仕 - 斜线一格
    if p.lower() == 'a':
        for dr, dc in [(1,1),(1,-1),(-1,1),(-1,-1)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 10 and 0 <= nc < 9:
                if red and nr < 7: continue  # 红仕不出九宫
                if not red and nr > 2: continue
                if nc < 3 or nc > 5: continue
                target = board[nr][nc]
                if target != '.' and red == target.isupper():
                    continue
                moves.append((nr, nc))
    
    # 将/帅 - 一格直线
    if p.lower() == 'k':
        for dr, dc in [(0,1),(0,-1),(1,0),(-1,0)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 10 and 0 <= nc < 9:
                if red and nr < 7: continue
                if not red and nr > 2: continue
                if nc < 3 or nc > 5: continue
                target = board[nr][nc]
                if target != '.' and red == target.isupper():
                    continue
                moves.append((nr, nc))
    
    return moves


# ============================================================
# Fairy-Stockfish 引擎封装
# ============================================================

class ChessAI:
    def __init__(self):
        self.proc = None
        self._start()
    
    def _start(self):
        self.proc = subprocess.Popen(
            ['fairy-stockfish'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1
        )
        self._cmd("ucci")
        self._read_until("ucciok")
        self._cmd("setoption name UCI_Variant value xiangqi")
        self._cmd("isready")
        self._read_until("readyok")
    
    def _cmd(self, text: str):
        if self.proc and self.proc.stdin:
            self.proc.stdin.write(text + "\n")
            self.proc.stdin.flush()
    
    def _read_line(self, timeout=0.5) -> str:
        if not self.proc or not self.proc.stdout: return ""
        r, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if r: return self.proc.stdout.readline().strip()
        return ""
    
    def _read_until(self, pattern: str, timeout=5.0) -> List[str]:
        lines = []
        start = time.time()
        while (time.time() - start) < timeout:
            line = self._read_line(0.2)
            if line:
                lines.append(line)
                if pattern in line:
                    break
        return lines
    
    def set_position(self, board: List[List[str]], turn: str = 'w'):
        fen = board_to_fen(board, turn)
        self._cmd(f"position fen {fen}")
    
    def get_best_move(self, board: List[List[str]], turn: str = 'w', 
                      depth: int = 14, timeout_ms: int = 5000) -> Dict:
        """获取引擎推荐的最佳走法"""
        self.set_position(board, turn)
        
        best_move = ""
        best_score = 0
        candidates = []
        
        self._cmd(f"go depth {depth}")
        
        start = time.time()
        while (time.time() - start) * 1000 < timeout_ms + 2000:
            line = self._read_line(0.3)
            if not line: continue
            if line.startswith("info"):
                r = {}
                m = re.search(r'depth\s+(\d+)', line)
                if m: r['depth'] = int(m.group(1))
                m = re.search(r'score\s+(cp|mate)\s+(-?\d+)', line)
                if m: r['score'] = int(m.group(2))
                m = re.search(r'multipv\s+(\d+)', line)
                if m: r['multipv'] = int(m.group(1))
                m = re.search(r'pv\s+((?:[a-g]\d[a-g]\d\s*)+)', line)
                if m:
                    pv_str = m.group(1).strip()
                    r['move'] = pv_str.split()[0] if pv_str else ""
                    r['pv'] = pv_str
                if 'move' in r and r['move']:
                    candidates.append(r)
            if line.startswith("bestmove"):
                parts = line.split()
                if len(parts) >= 2:
                    best_move = parts[1]
                break
        
        self._cmd("stop")
        
        # 去重
        grouped = {}
        for c in candidates:
            mp = c.get('multipv', 1)
            grouped[mp] = c
        
        best_score = 0
        for mp in sorted(grouped.keys()):
            c = grouped[mp]
            if mp == 1:
                best_score = c.get('score', 0)
        
        return {
            'best_move': best_move,
            'score': best_score,
            'candidates': [grouped[k] for k in sorted(grouped.keys())[:5]]
        }
    
    def stop(self):
        if self.proc:
            self._cmd("quit")
            try: self.proc.wait(2)
            except: self.proc.kill()
            self.proc = None
    
    def __del__(self):
        self.stop()


# ============================================================
# 坐标转换
# ============================================================

def board_to_ucci(board: List[List[str]], fr: int, fc: int, tr: int, tc: int) -> str:
    """棋盘坐标(r,c) → UCCI 坐标"""
    # minixiangqi 变体用 a-g 文件, 0-6 行
    # xiangqi 变体: a-i 文件(0-8列), 0-9行(0=黑底,9=红底)
    col = chr(ord('a') + fc)  # 列0=a, 列8=i
    return f"{col}{fr}{col}{tr}"

def ucci_to_board(ucci_move: str) -> Tuple[int,int,int,int]:
    """UCCI → 棋盘坐标"""
    if len(ucci_move) < 4:
        return (0,0,0,0)
    fr = int(ucci_move[1])
    fc = ord(ucci_move[0]) - ord('a')
    tr = int(ucci_move[3])
    tc = ord(ucci_move[2]) - ord('a')
    return (fr, fc, tr, tc)


# ============================================================
# 游戏主循环
# ============================================================

def move_to_text(board: List[List[str]], fr: int, fc: int, tr: int, tc: int) -> str:
    """生成中文着法文本"""
    p = board[fr][fc]
    name = PIECES.get(p, '?')
    if not p or p == '.':
        return "?"
    
    # 中文列号: 红方从右到左 1-9
    col_cn = '一二三四五六七八九'
    from_col = col_cn[8 - fc]  # 右路=1, 左路=9
    to_col = col_cn[8 - tc]
    
    if fr == tr:
        action = "平"
        target = to_col
    elif (p.isupper() and fr > tr) or (not p.isupper() and fr < tr):
        # 红方行号变小=前进, 黑方行号变大=前进
        action = "进"
        target = to_col
    else:
        action = "退"
        target = to_col
    
    return f"{name}{from_col}{action}{target}"


def main():
    # 清屏
    os.system('clear')
    
    board = fen_to_board(INITIAL_FEN)
    turn = 'w'  # w=红方先手
    selected = None  # 当前选中的棋子 (r, c)
    legal_moves = []
    last_move_text = ""
    move_history = []
    
    # 启动 AI
    ai = ChessAI()
    
    print("")
    print(f"   🀄️  中国象棋 - Fairy-Stockfish AI")
    print(f"   {'='*36}")
    print(f"   你走红方（先手），AI走黑方")
    print(f"   选中棋子后显示合法走法")
    print(f"   快捷键: r=重开, q=退出, space=AI走棋")
    print(f"   {'='*36}")
    print()
    
    while True:
        print_board(board, highlights=legal_moves, cursor=selected, last_move=last_move_text)
        
        # 显示状态
        turn_name = "红方" if turn == 'w' else "黑方"
        if (turn == 'w' and not move_history) or (move_history and len(move_history) % 2 == 0):
            player_label = "【你】"
        else:
            player_label = ""
        print(f"   现在是 {turn_name} 走棋 {player_label}")
        print(f"   步数: {len(move_history)//2 + 1}")
        print()
        
        # 等待输入
        try:
            cmd = input("  输入命令: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break
        
        if cmd == 'q':
            print("再见！")
            break
        
        if cmd == 'r':
            board = fen_to_board(INITIAL_FEN)
            turn = 'w'
            selected = None
            legal_moves = []
            move_history = []
            last_move_text = ""
            os.system('clear')
            continue
        
        if cmd == '':
            continue
        
        # AI 走棋
        if cmd == ' ' or cmd == 'ai':
            ai_turn = 'b' if turn == 'w' else 'w'  # AI 走黑方
            print("  ⏳ AI 思考中...")
            result = ai.get_best_move(board, ai_turn, depth=16, timeout_ms=6000)
            ucci_move = result.get('best_move', '')
            if ucci_move and len(ucci_move) == 4:
                fr, fc, tr, tc = ucci_to_board(ucci_move)
                text = move_to_text(board, fr, fc, tr, tc)
                # 执行走子
                if 0 <= fr < 10 and 0 <= fc < 9 and 0 <= tr < 10 and 0 <= tc < 9:
                    board[tr][tc] = board[fr][fc]
                    board[fr][fc] = '.'
                    move_history.append(ucci_move)
                    last_move_text = f"AI {text}"
                    print(f"  ✅ AI: {text} ({ucci_move})")
                    turn = 'w'  # 回到你的回合
            else:
                print("  ⚠️ AI 未能算出走法，请手动走棋")
            os.system('clear')
            continue
        
        # 走子: "a1b1" 或 "a1 b1" 格式
        cmd_parts = cmd.split()
        if len(cmd_parts) == 2:
            from_pos, to_pos = cmd_parts
            if len(from_pos) == 2 and len(to_pos) == 2:
                # "a1" 格式
                from_c = ord(from_pos[0]) - ord('a')
                from_r = int(from_pos[1])
                to_c = ord(to_pos[0]) - ord('a')
                to_r = int(to_pos[1])
                
                if 0 <= from_r < 10 and 0 <= from_c < 9 and 0 <= to_r < 10 and 0 <= to_c < 9:
                    p = board[from_r][from_c]
                    if p != '.' and (p.isupper()) == (turn == 'w'):
                        # 检查合法
                        if (to_r, to_c) in find_legal_moves(board, from_r, from_c):
                            text = move_to_text(board, from_r, from_c, to_r, to_c)
                            board[to_r][to_c] = p
                            board[from_r][from_c] = '.'
                            move_history.append(board_to_ucci(board, from_r, from_c, to_r, to_c))
                            last_move_text = text
                            print(f"  ✅ 你: {text}")
                            turn = 'b'  # 换AI
                            selected = None
                            legal_moves = []
                            os.system('clear')
                            continue
                        else:
                            print("  ❌ 非法走法")
                    else:
                        print("  ❌ 这不是你的棋")
                else:
                    print("  ❌ 坐标越界")
            else:
                print("  ❌ 格式: 'a7 a6' (起点 终点)")
            os.system('clear')
            continue
        
        # 单击选棋: "a1"
        if len(cmd) == 2:
            cc = ord(cmd[0]) - ord('a')
            rr = int(cmd[1])
            if 0 <= rr < 10 and 0 <= cc < 9:
                p = board[rr][cc]
                if p != '.' and (p.isupper()) == (turn == 'w'):
                    selected = (rr, cc)
                    legal_moves = find_legal_moves(board, rr, cc)
                    print(f"  ✅ 选中: {PIECES.get(p, '?')} ({cmd})")
                    print(f"     合法走法: {len(legal_moves)} 个")
                else:
                    if selected:
                        # 尝试走棋到目标
                        sr, sc = selected
                        if (rr, cc) in legal_moves:
                            p2 = board[sr][sc]
                            text = move_to_text(board, sr, sc, rr, cc)
                            board[rr][cc] = p2
                            board[sr][sc] = '.'
                            move_history.append(board_to_ucci(board, sr, sc, rr, cc))
                            last_move_text = text
                            print(f"  ✅ 你: {text}")
                            turn = 'b'
                            selected = None
                            legal_moves = []
                        else:
                            print(f"  ❌ 这不是合法走法")
                            selected = None
                            legal_moves = []
                    else:
                        print(f"  ❌ 这不是你的棋 ({cmd} = {PIECES.get(p, '?')})")
            else:
                print("  ❌ 坐标越界")
            os.system('clear')
            continue
        
        if cmd == 'selected' and selected:
            print(f"  已选中: ({selected[0]},{selected[1]}) = {PIECES.get(board[selected[0]][selected[1]], '?')}")
            continue
        
        print(f"  ❌ 不识别的命令: {cmd}")
        time.sleep(1)
        os.system('clear')
    
    ai.stop()


if __name__ == "__main__":
    main()
