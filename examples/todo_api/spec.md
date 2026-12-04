# To-do API requirements

REQ-1: POST /todos with a title creates a to-do that is not done and returns 201 with its id.
REQ-2: A title that is empty or longer than 100 characters is rejected with 422.
REQ-3: GET /todos?done=false returns only to-dos that are not done.
REQ-4: GET /todos?done=true returns only to-dos that are done.
REQ-5: POST /todos/<id>/complete marks the to-do as done; an unknown id returns 404.
REQ-6: DELETE /todos/<id> removes the to-do and returns 204; deleting it again returns 404.
REQ-7: The API should handle lots of users.
