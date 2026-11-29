"""Built-in connectors."""
from aethrion.connect.connectors.gmail import GmailConnector
from aethrion.connect.connectors.google_workspace import GoogleCalendarConnector, GoogleDriveConnector
from aethrion.connect.connectors.imap_smtp import ImapSmtpConnector
from aethrion.connect.connectors.outlook import OutlookConnector


def builtin_connectors():
    return [GmailConnector(), OutlookConnector(), ImapSmtpConnector(), GoogleCalendarConnector(), GoogleDriveConnector()]
