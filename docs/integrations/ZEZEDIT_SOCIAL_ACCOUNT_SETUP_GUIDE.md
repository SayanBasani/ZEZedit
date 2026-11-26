# ZEZEdit 2.0 — Social Account Setup Guide (User Guide)

Welcome to the **Social Accounts Connection Center** in ZEZEdit 2.0. You only need to connect each social account **once**—ZEZEdit never asks for your social-media passwords.

---

## 1. Opening Social Accounts

1. Make sure Social Publishing is enabled in your ZEZEdit installation.
2. In the left sidebar, click **Social Accounts** (or visit `/social/accounts`).
3. You will see three platform cards: **YouTube**, **Instagram**, and **Facebook**.

---

## 2. Connecting a YouTube Channel

1. Click **Add Account** on the **YouTube** card to open the step-by-step wizard.
2. **Step 1 (Introduction):** Read what permissions are requested and click **Continue to Authorization**.
3. **Step 2 (Google Sign-In):** Click **Continue with Google**. An official Google sign-in page opens. Choose the Google account that manages your YouTube channel.
4. **Step 3 (Approve Permissions):** Review and approve the requested YouTube permissions (`youtube.upload` and `youtube.readonly`).
5. **Step 4 (Select Channel):** ZEZEdit lists all YouTube channels on that Google account. Check the channel(s) you want to connect and give each a friendly display label (for example, *Main Channel* or *Shorts Hub*).
6. **Step 5–6 (Save & Complete):** Click **Complete Connection**. Your channel now appears under **Connected Accounts** with status **connected**.

---

## 3. Connecting an Instagram Account

> **Important Requirement:** Instagram only allows direct API publishing for **Business** or **Creator** (Professional) accounts. Personal Instagram accounts cannot use the official Content Publishing API—if you have a personal account, ZEZEdit will explain this and you can still use **Manual Upload Fallback** later.

1. Click **Add Account** on the **Instagram** card.
2. Follow Steps 1–3 to confirm you have a Professional account and review permissions.
3. Click **Continue with Instagram / Meta** and approve access on the official authorization screen.
4. ZEZEdit checks your account type. If eligible (**Business** or **Creator**), select the account and click **Finish Setup**.

---

## 4. Connecting Facebook Pages

> **Important Requirement:** Meta only supports API video publishing to **Facebook Pages**, not personal Facebook profiles.

1. Click **Add Account** on the **Facebook** card.
2. Review Page publishing requirements and click **Continue with Facebook**.
3. On the Meta dialog, make sure all Pages you want to manage remain checked.
4. ZEZEdit lists your eligible Pages (with `CREATE_CONTENT` / `MANAGE` permission). Select one or more Pages, add optional labels, and click **Finish Setup**.

---

## 5. Managing, Reconnecting & Disconnecting Accounts

- **Rename Label:** Click the pencil icon next to any connected account to change its display label in ZEZEdit.
- **Validate / Refresh:** Click **Validate** to verify authorization or refresh an expired YouTube token.
- **Reconnect:** If an account shows **expired** or **requires_reconnection**, click **Reconnect** to re-authorize cleanly.
- **Disconnect:** Click **Disconnect** and confirm. ZEZEdit revokes access where supported and deletes its stored tokens—your publication history and previously published videos on the platform are **not** deleted.

---

## 6. Troubleshooting Common Issues

| Issue | What Happened | How to Fix |
| :--- | :--- | :--- |
| **Authorization cancelled** | You closed or cancelled the Google/Meta screen. | Click **Retry Authorization** in the wizard. |
| **No eligible YouTube channel** | The selected Google account has no YouTube channel. | Create a channel on YouTube.com or pick a different Google account. |
| **Instagram account unsupported** | Account is set to Personal. | Switch to Business/Creator in Instagram app settings, or use Manual Upload Fallback. |
| **Facebook Page missing** | You don't manage any Pages or unchecked them during login. | Reconnect and ensure your Pages are checked in Meta's permission dialog. |
| **Redirect URI mismatch** | Developer app callback URL doesn't match ZEZEdit. | Copy the exact callback URL from the **Setup Guide** (`Book` icon) into Google/Meta settings. |
| **Configuration missing** | One-time server OAuth keys aren't set yet. | Ask your administrator to configure `.env` using the Application Configuration Guide. |
