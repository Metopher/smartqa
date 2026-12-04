from core.db import create_project, delete_project, get_project, list_projects, update_project_spec

pid = create_project("demo", "https://github.com/someone/repo", "REQ-1: something")
print("created:", pid)
print("get:", get_project(pid))

update_project_spec(pid, "REQ-1: something new")
print("after update:", get_project(pid)["spec"])

print("count:", len(list_projects()))

delete_project(pid)
print("after delete:", get_project(pid))