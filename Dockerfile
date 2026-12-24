FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV TWIGGY_DB=/data/twiggy.sqlite3
ENV INTERNAL_MCP_URL=http://127.0.0.1:8000/mcp
RUN mkdir /data
EXPOSE 8000
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000"]
