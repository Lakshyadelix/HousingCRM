"""Services: business rules.

Routes (web or API) call services; services call repositories. A service function
is one business action ("create a tenant", "archive a tenant") and runs inside ONE
transaction (`with conn:`), so it either fully happens or doesn't happen at all.
"""
