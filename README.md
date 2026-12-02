# cc-dyefast-lab · 色牢度染厂台

其他垂类 · 纺织印染色牢度与出厂色卡。

- 后端：Falcon + Waitress + SQLite  
- 前端：多 HTML 真翻页 + 织机双栏靛蓝  
- 端口：**13400**  
- 账号：`dispatcher` / `dyefast`（写）或 `observer` / `dyefast`（只读）

## 主链八页（避开坞检/冷链/矿样/窑火同骨）

坯布入厂 → 染液配方 → 轧染开车 → 皂洗牢度 → 摩擦牢度 → 日晒牢度 → 色差判级 → 出厂色卡

## 本地

```powershell
cd claude-workspace\scripts
python _smoke_lab_access.py --dir ..\cc-dyefast-lab --keep-up
# http://127.0.0.1:13400/login
```
