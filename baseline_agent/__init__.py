"""baseline_agent: an autonomous agent that maintains a structured
market baseline workbook from public sources.

The agent collects items from an allowlist of public feeds, classifies
them under explicit rules, renders them into a fixed workbook format,
and records anything it cannot resolve as an open item. It sends no
messages, publishes nothing, and writes only inside the output
directory it is given.
"""

__version__ = "0.1.0"
