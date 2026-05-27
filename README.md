# AI 相册文案生成器

这是一个本地可运行的 Web MVP：用户上传真实照片，系统自动生成朋友圈文案，并用固定模板合成相册。相册中的每张小图都来自用户上传文件，不使用 AI 随机补图。

## 运行方式

```powershell
pip install -r backend/requirements.txt
npm install
npm --prefix frontend install
npm run dev
```

打开：

```text
http://127.0.0.1:5173
```

## 测试

```powershell
npm test
```

测试会覆盖：

- 少于 6 张照片不能上传。
- 6 张照片可以生成高清版。
- 生成后扣除 200,000 Token。
- 重复提交同一任务不会重复扣费。
- 水印版升级高清只补扣 100,000 Token。
- 超过 12 张照片不能上传。

## 主要目录

- `frontend/`：React Web 页面。
- `backend/`：FastAPI 接口、SQLite 数据、本地图片存储、相册合成。
- `tests/`：后端主流程测试。

本地数据默认保存在 `backend/data/`，可删除后重新开始。

## 使用 MySQL

不要把数据库密码写进代码。启动前在当前 PowerShell 会话中设置环境变量：

```powershell
$env:APP_DB_BACKEND="mysql"
$env:MYSQL_HOST="175.27.252.26"
$env:MYSQL_PORT="3306"
$env:MYSQL_USER="root"
$env:MYSQL_PASSWORD="你的数据库密码"
$env:MYSQL_DATABASE="ai_album"
npm run dev
```

后端启动时会自动创建 `ai_album` 数据库和所需数据表。
