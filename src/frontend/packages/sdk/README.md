<div align="center">

# 🗂️ Drive SDK

</div>

## File picker

`openPicker` opens Drive in a popup and resolves with the files the user picked.

```ts
import { openPicker } from "@gouvfr-lasuite/drive-sdk";

const result = await openPicker({
  url: "https://drive.example.com/sdk",
  apiUrl: "https://drive.example.com/api/v1.0",
});

if (result.type === "picked") {
  console.log(result.items);
}
```

Drive does not change the sharing of a picked file behind the user's back. When the user
picks files that are not already shared with a public link, Drive asks how to share them
before handing them over:

- **Share via link**: the user chooses who can open the link (logged-in users or anyone)
  and whether they can edit.
- **Share with recipients**: only offered when the consumer app gives `recipients`. The
  user chooses their role, and Drive invites the people who do not have access yet.
  Drive only accepts recipients from the consumer apps listed in its
  `SDK_CORS_ALLOWED_ORIGINS` setting, recognized from the `Referer` of the popup: don't
  open the picker with a `no-referrer` policy.
- **Add**: hands the files over without changing their sharing.

```ts
await openPicker({
  ...config,
  // The people the consumer app is about to send the files to.
  recipients: [{ email: "colleague@example.com" }],
});
```

A service that downloads the picked files on behalf of the user with their access token
(see the resource server documentation of Drive) has no use for this choice. It can skip
it, and the files are then handed over without any change to their sharing:

```ts
await openPicker({ ...config, skipShareModal: true });
```

`skipShareModal` can't be combined with `recipients`: nothing is shared in this mode, so the
types refuse both options together, and Drive ignores the recipients if it gets both.

These options travel in the URL fragment of the popup, so they never reach Drive's server
logs.
