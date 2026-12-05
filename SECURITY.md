# Security and privacy

QuickClip reads new text placed on the Windows clipboard while it runs and shows it in a temporary preview. It saves preview text only after you click **添加**. Saved clips are stored in `%LOCALAPPDATA%\QuickClip\quickclip.db`; preferences are stored in the same directory. Copying a saved clip writes it back to the system clipboard.

Clipboard contents may include secrets. Review the preview before saving, and avoid sharing your database or screenshots containing private text. QuickClip does not need a network connection for its documented features.

For a suspected vulnerability, contact the maintainer privately through the repository owner's GitHub profile. Do not include real secrets in a report. A dedicated private reporting channel can be configured after the repository is created.

