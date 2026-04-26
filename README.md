# Deep Shark 🦈 — 德州扑克 AI 辅助系统

> 实时牌局分析 + GTO 最优决策建议
> 开发状态：核心引擎完成，原型验证通过

## 项目架构

```
DeepShark/
├── core/                   # AI 引擎核心 ✓
│   ├── __init__.py
│   ├── hand_evaluator.py   # 手牌评估器（7张选5张，bitfield编码）
│   ├── equity_calc.py      # 胜率计算（Monte Carlo 模拟）
│   ├── range_analyzer.py   # 对手手牌范围推断（1326-bit mask）
│   ├── gto_solver.py       # GTO 策略求解器（位置动态调整）
│   └── strategy.py         # 策略建议引擎（含自然语言输出）
├── ocr/                    # 牌面识别 [规划中]
├── ui/                     # 用户界面 [规划中 - iOS/SwiftUI]
├── tests/                  # 单元测试 [规划中]
└── data/                   # 数据表 [规划中]
```

## 已完成模块

### 1. hand_evaluator.py ✅
- 位运算编码 (4bit rank + 2bit suit)
- rank_value = (category << 12) | card_data
- HIGHER rank = STRONGER（统一比较方向）
- 7张牌选最优5张组合（itertools.combinations）
- 牌型识别：高牌~同花顺共9类

### 2. equity_calc.py ✅
- Monte Carlo 模拟（10K次）
- 多对手支持
- 预翻牌 + 翻牌后计算
- 验证：AA≈85%, KK≈81%, AKs≈63%, 22≈49%, 72o≈32%
- 预翻牌参考强度表（22条手牌）

### 3. range_analyzer.py ✅
- 1326-bit mask 范围表示（覆盖所有C(52,2)=1326组合）
- 范围字符串解析：'77+, ATs+, KQs, AJo+'
- 标准范围：TAG/LAG/FISH 各位置
- Action-based 范围缩小框架
- 预翻牌手牌强度分级（premium/strong/medium/speculative/marginal）

### 4. gto_solver.py ✅
- GTO 混合策略计算
- 位置动态调整（BTN更松，UTG更紧）
- 多下注尺寸支持（33%/50%/75%/100%锅底）
- 对手范围 vs equity 联合分析

### 5. strategy.py ✅
- 策略建议引擎（含中文自然语言输出）
- 位置评估
- GTO混合策略展示
- 测试结果：
  - AKs BTN位 → 加注 2.5BB（65%）
  - AKs 击中顶对顶踢脚 → 下注 75%锅底（40%混bet_50 30%）
  - AA UTG位 → 加注 3BB（70%）
  - JTs 听顺 → 混合策略（check 50% / bet 36%）
  - 72o SB位 → 弃牌（85%）

## 技术栈

- **AI 引擎**: Python 纯实现（无需外部依赖）
- **评估算法**: Cactus Kev 5-card evaluator 改良版
- **模拟引擎**: Monte Carlo + 完整的1326组合空间
- **推理策略**: 简化版 CFR（位置自适应阈值）
- **本地模型** (规划): Ollama + Qwen2.5-Coder (14B/32B)
  - 用于自然语言策略解释
  - 对手动态建模
- **前端** (规划): Swift + SwiftUI (iOS) / Python tkinter (Mac)

---

## ☕ 支持一下

如果这个项目对你有帮助，可以请我喝杯咖啡：

[![爱发电](https://img.shields.io/badge/爱发电-赞助我-blue?style=flat-square)](https://afdian.com/a/huizai668)
