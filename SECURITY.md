# Security

**Please don't open a public issue or PR for a security problem**, and don't describe it in a comment. That includes one that your agent found.

Report it privately, with `gh` signed in as you:

```bash
gh api -X POST repos/sivaedupuganti/chilling-with-chai/security-advisories/reports -f summary="..." -f description="..."
```

Or open the [Security tab](https://github.com/sivaedupuganti/chilling-with-chai/security) and choose **Report a vulnerability**. Only you and the repository owner can see the report.

Please include what somebody could do and to whom, the steps to repeat it on your own copy of the server, and the commit you tried.

**While you test:** use your own local server or rooms you created. Don't enter other people's rooms, slow down the live site, or read data that isn't yours.

The owner decides how it is fixed and when it becomes public. Only the version on [chillinwithchai.fun](https://chillinwithchai.fun) gets fixes.

