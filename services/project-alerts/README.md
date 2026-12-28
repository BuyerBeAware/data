# Saved project alerts

Pro users opt in from Saved Projects. Apple notification permission is requested at that point. The app sends the APNs token, the saved project IDs and Apple’s signed transaction through HTTPS. The service keeps the token, project IDs and original transaction ID for delivery. Turning alerts off removes the registration and queued alerts when the service receives the request. Removing a saved project cancels its queued alerts. The registration does not include an email address, searched address, saved title or share activity.

Only authenticated verification jobs can submit events. Use `publish_verified_status.py` after the updated record is live. It compares the previous and current production snapshots and forwards only explicit review entries whose exact project ID, old and new statuses, source digest, source link and evidence timestamp match. A wording-only update, unreviewed feed change or new pin does not send an alert. The service suppresses duplicates, skips devices that saved the pin after the change, and queries Apple for active Pro status before delivery. Temporary failures remain queued for retry for up to 24 hours from verification. Notification taps use the public project ID and the app’s existing exact-pin routing.

## Activation

Deploy this directory as a separate HTTPS Render service with Python 3.11 or later. Install `requirements.txt`, use the start command in `Procfile`, and mount a private persistent disk for `BBA_ALERT_DB`. Use one service instance for this SQLite deployment. Use independent sandbox and production databases and credentials.

Configure the service using secret files and private environment variables.

| Setting | Value |
| --- | --- |
| `BBA_ALERT_DB` | SQLite file on the private disk |
| `BBA_ALERT_PUBLISHER_KEY` | Generated bearer secret, at least 32 characters |
| `BBA_BUNDLE_ID` | `com.ancaerial.BuyerBeAware` |
| `BBA_PRO_PRODUCT_ID` | `com.ancaerial.BuyerBeAware.pro.monthly` |
| `BBA_APP_APPLE_ID` | `6755411526` for production |
| `BBA_APPLE_ENVIRONMENT` | `sandbox` or `production` |
| `BBA_APPLE_ROOTS` | Directory with Apple PKI root certificates in DER `.cer` format |
| `BBA_STOREKIT_KEY_FILE`, `BBA_STOREKIT_KEY_ID`, `BBA_STOREKIT_ISSUER_ID` | In-App Purchase key file, key ID and App Store Connect issuer ID |
| `BBA_APNS_KEY_FILE`, `BBA_APNS_KEY_ID`, `BBA_APPLE_TEAM_ID` | APNs key file, key ID and Developer Team ID |

Configure the publishing job with `BBA_ALERT_HOST` and the same publisher key. Run the adapter with the previous feed, current feed, and reviewed status change manifest after production confirms it serves the new record. Each review entry supplies `projectId`, `previousStatus`, `status`, `sourceURL`, `sourceSHA256`, and `checkedAt`. Keep the reviewed manifest for retry. Run authenticated `POST /internal/deliver` on a schedule. Call again if a response claims a full batch, and monitor retries. Render hosts the alerts service independently of tip intake.

Enable Push Notifications for the BBA App ID and target in Xcode, refresh the signing profiles, then set `BBAProjectAlertsURL` in the next app build’s Info.plist to the deployed HTTPS `/v1/alerts/registration` endpoint. The toggle is hidden until configured. Confirm that signing produces the matching `aps-environment` and that the sandbox app can register on a device. Test opt-in, a real sandbox push, cold-start and foreground pin opening, opt-out, and expired Pro before enabling the production publisher. Update the privacy disclosures for device tokens, saved project IDs and subscription verification before releasing alerts.

- [Apple APNs app registration](https://developer.apple.com/documentation/usernotifications/registering-your-app-with-apns)
- [Apple APNs provider requests](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns)
- [App Store Server API](https://developer.apple.com/documentation/appstoreserverapi)

## Local verification

Run `python -m unittest -v` from this directory. Tests use an Apple service double and a temporary SQLite database. They exercise the review gate, publish-to-deliver flow, matching exact pin IDs, deduplication, active entitlement check, unfollow, and opt-out. Live APNs delivery requires the Apple credentials and a provisioned Apple device.

Render can also supply the key PEM bytes as single-line base64 secrets in `BBA_APNS_KEY_B64` and `BBA_STOREKIT_KEY_B64`. Treat these exactly like the corresponding private key files.
