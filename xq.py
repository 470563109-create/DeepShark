#!/usr/bin/env python3
"""
中国象棋 - 老板专用版
====================
用法: python3 xq.py

棋盘直接显示行号(1-10)和列号(1-9)。
你走红方(先手)，AI自动走黑方。

例：炮八平五 → 输入: 8 2 5 2
选棋再走 → 输入: 8 2 回车 → 5 2 回车
"""

import os, sys, subprocess, select, time

INIT = [
    ['r','n','b','a','k','a','b','n','r'],
    ['.','.','.','.','.','.','.','.','.'],
    ['.','c','.','.','.','.','.','c','.'],
    ['p','.','p','.','p','.','p','.','p'],
    ['.','.','.','.','.','.','.','.','.'],
    ['.','.','.','.','.','.','.','.','.'],
    ['P','.','P','.','P','.','P','.','P'],
    ['.','C','.','.','.','.','.','C','.'],
    ['.','.','.','.','.','.','.','.','.'],
    ['R','N','B','A','K','A','B','N','R'],
]

CN = {'R':'车','N':'马','B':'相','A':'仕','K':'帅','C':'炮','P':'兵',
      'r':'车','n':'马','b':'象','a':'士','k':'将','c':'炮','p':'卒'}

def show(b):
    print()
    print("     一  二  三  四  五  六  七  八  九")
    for r in range(10):
        s = f" {r+1:>2}  "
        for c in range(9):
            p = b[r][c]
            if p == '.': s += "  ·"
            elif p.isupper(): s += f" 红{CN[p][0]}"
            else: s += f" 黑{CN[p][0]}"
        if r == 0: s += "  黑方"
        elif r == 9: s += "  红方(你)"
        elif r == 4: s += "  楚河"
        elif r == 5: s += "  汉界"
        print(s)
    print("     一  二  三  四  五  六  七  八  九")
    print()

def moves_of(b, r, c):
    p = b[r][c]
    if p == '.': return []
    red = p.isupper()
    m = []
    for dr,dc in [(0,1),(0,-1),(1,0),(-1,0)]:
        nr,nc = r+dr,c+dc
        while 0<=nr<10 and 0<=nc<9:
            t=b[nr][nc]
            if t=='.': m.append((nr,nc))
            else:
                if red!=t.isupper(): m.append((nr,nc))
                break
            nr+=dr;nc+=dc
    if p.lower()=='n':
        for dr,dc in [(2,1),(2,-1),(-2,1),(-2,-1),(1,2),(1,-2),(-1,2),(-1,-2)]:
            nr,nc=r+dr,c+dc
            if 0<=nr<10 and 0<=nc<9:
                t=b[nr][nc]
                if t=='.' or red!=t.isupper(): m.append((nr,nc))
    if p.lower()=='b':
        for dr,dc in [(2,2),(2,-2),(-2,2),(-2,-2)]:
            nr,nc=r+dr,c+dc
            if 0<=nr<10 and 0<=nc<9:
                if (red and nr<5) or (not red and nr>4): continue
                t=b[nr][nc]
                if t=='.' or red!=t.isupper(): m.append((nr,nc))
    if p.lower()=='a':
        for dr,dc in [(1,1),(1,-1),(-1,1),(-1,-1)]:
            nr,nc=r+dr,c+dc
            if 0<=nr<10 and 0<=nc<9:
                if (red and nr<7) or (not red and nr>2): continue
                if nc<3 or nc>5: continue
                t=b[nr][nc]
                if t=='.' or red!=t.isupper(): m.append((nr,nc))
    if p.lower()=='k':
        for dr,dc in [(0,1),(0,-1),(1,0),(-1,0)]:
            nr,nc=r+dr,c+dc
            if 0<=nr<10 and 0<=nc<9:
                if (red and nr<7) or (not red and nr>2): continue
                if nc<3 or nc>5: continue
                t=b[nr][nc]
                if t=='.' or red!=t.isupper(): m.append((nr,nc))
    return list(set(m))

def ai_move(b):
    """调用 fairy-stockfish 算一步"""
    rows = []
    for row in b:
        r=''; d=0
        for cell in row:
            if cell=='.': d+=1
            else:
                if d: r+=str(d);d=0
                r+=cell
        if d: r+=str(d)
        rows.append(r)
    fen = '/'.join(rows)+' b'
    
    p = subprocess.Popen(['fairy-stockfish'],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
    p.stdin.write('ucci\n'); p.stdin.flush(); time.sleep(0.3)
    p.stdin.write('setoption name UCI_Variant value xiangqi\n')
    p.stdin.write('isready\n'); p.stdin.flush(); time.sleep(0.3)
    p.stdin.write(f'position fen {fen}\n')
    p.stdin.write('go depth 12\n'); p.stdin.flush()
    
    best=''; start=time.time()
    while time.time()-start<6:
        r,_,_ = select.select([p.stdout],[],[],0.3)
        if r:
            l = p.stdout.readline().strip()
            if l.startswith('bestmove'):
                parts=l.split()
                if len(parts)>=2: best=parts[1]; break
    p.terminate()
    return best

def main():
    os.system('clear')
    b = [row[:] for row in INIT]
    turn = 0
    
    print('='*50)
    print('  中国象棋 - 你(红方) vs AI(黑方)')
    print('='*50)
    print('  输入: 行 列 目标行 目标列')
    print('  例: "8 2 5 2" = 炮八平五')
    print('  也可分两步: 8 2 回车 → 5 2 回车')
    print('  r=重开  q=退出')
    print()
    
    while True:
        show(b)
        print(f'第{turn//2+1}步 ', end='')
        
        if turn % 2 == 1:
            print('【AI思考...】')
            best = ai_move(b)
            if best and len(best)>=4:
                fr,fc = int(best[1]), ord(best[0])-97
                tr,tc = int(best[3]), ord(best[2])-97
                if 0<=fr<10 and 0<=fc<9 and 0<=tr<10 and 0<=tc<9:
                    p = b[fr][fc]
                    cols='九八七六五四三二一'
                    name = CN[p]
                    fc_cn=cols[fc]; tc_cn=cols[tc]
                    act = '平' if fr==tr else ('进' if (p.isupper() and fr>tr) or (not p.isupper() and fr<tr) else '退')
                    text = f'{name}{fc_cn}{act}{tc_cn}'
                    b[tr][tc] = b[fr][fc]; b[fr][fc] = '.'
                    turn += 1
                    print(f'AI: {text}')
                    input('按回车继续...')
                    os.system('clear'); continue
            print('AI计算失败')
            turn += 1
            os.system('clear'); continue
        
        print('【你的回合】')
        cmd = input('> ').strip().replace(',',' ').replace('-',' ')
        if cmd == 'q': return
        if cmd == 'r':
            b = [row[:] for row in INIT]; turn = 0
            os.system('clear'); continue
        if not cmd: continue
        
        parts = cmd.split()
        if len(parts) >= 4:
            fr,fc,tr,tc = int(parts[0])-1, int(parts[1])-1, int(parts[2])-1, int(parts[3])-1
        elif len(parts) == 2:
            fr,fc = int(parts[0])-1, int(parts[1])-1
            if b[fr][fc] == '.': print('没棋子\n'); continue
            if not b[fr][fc].isupper(): print('黑方的棋\n'); continue
            mvs = moves_of(b, fr, fc)
            print(f'可走: {" ".join(f"{r+1},{c+1}" for r,c in mvs)}')
            more = input('走到: ').strip().replace(',',' ').replace('-',' ')
            if not more: continue
            mp = more.split()
            if len(mp) < 2: continue
            tr,tc = int(mp[0])-1, int(mp[1])-1
        else:
            print('格式: 8 2 5 2'); continue
        
        if not (0<=fr<10 and 0<=fc<9 and 0<=tr<10 and 0<=tc<9):
            print('越界\n'); continue
        if b[fr][fc]=='.': print('没棋子\n'); continue
        if not b[fr][fc].isupper(): print('黑方的棋\n'); continue
        if (tr,tc) not in moves_of(b, fr, fc):
            print('非法走法\n'); continue
        
        p = b[fr][fc]
        cols='九八七六五四三二一'
        name = CN[p]
        fc_cn=cols[fc]; tc_cn=cols[tc]
        act = '平' if fr==tr else ('进' if (p.isupper() and fr>tr) or (not p.isupper() and fr<tr) else '退')
        text = f'{name}{fc_cn}{act}{tc_cn}'
        
        b[tr][tc] = p; b[fr][fc] = '.'
        turn += 1
        print(f'你: {text}\n')
        os.system('clear')

if __name__ == '__main__':
    main()
