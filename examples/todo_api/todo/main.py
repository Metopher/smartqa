"""FastAPI routes for the to-do API (state is kept in memory)."""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class NewTodo(BaseModel):
    """Body of POST /todos."""
    title: str = Field(min_length=1, max_length=100)


def create_app():
    """Build the FastAPI app with an empty in-memory to-do list."""
    app = FastAPI()
    todos = {}

    @app.post("/todos", status_code=201)
    def add_todo(body: NewTodo):
        """Add a to-do; it starts as not done."""
        todo_id = len(todos) + 1
        todos[todo_id] = {"id": todo_id, "title": body.title, "done": False}
        return todos[todo_id]

    @app.get("/todos")
    def list_todos(done: bool | None = None):
        """List to-dos, optionally only done (done=true) or open (done=false) ones."""
        items = list(todos.values())
        # BUG (planted for the demo): `if done:` skips the filter for done=false,
        # so asking for open to-dos returns every to-do. Should be `is not None`.
        if done:
            items = [t for t in items if t["done"] == done]
        return items

    @app.post("/todos/{todo_id}/complete")
    def complete_todo(todo_id: int):
        """Mark a to-do as done."""
        if todo_id not in todos:
            raise HTTPException(404, "not found")
        todos[todo_id]["done"] = True
        return todos[todo_id]

    @app.delete("/todos/{todo_id}", status_code=204)
    def delete_todo(todo_id: int):
        """Delete a to-do."""
        if todos.pop(todo_id, None) is None:
            raise HTTPException(404, "not found")

    return app
