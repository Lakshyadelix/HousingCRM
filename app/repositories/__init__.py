"""Repositories: the ONLY modules that contain SQL.

Each repository is a set of plain functions that take a connection and return
dicts. Swapping SQLite for PostgreSQL would mean changing only this package.
"""
