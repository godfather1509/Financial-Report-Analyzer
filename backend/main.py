import uvicorn

# FastAPI handles our API routes, while Uvicorn is the web server that listens
# for HTTP requests and passes them to FastAPI.
# Calling `uvicorn.run(...)` here lets you start the backend simply with `python main.py`.
if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
