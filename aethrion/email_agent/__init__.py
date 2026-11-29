"""AETHRION Mail Agent: reads, answers and sends routine EMSYLLIS email.

Replies come only from AETHRION's own released chat model. If that model is
unavailable the agent sends nothing and reports ``model_unavailable``.
Mailbox access goes through AETHRION CONNECT (aethrion.connect).
"""
