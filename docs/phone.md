# The research feed on your phone

The feed runs on the Mac. Your phone opens it over Tailscale, a private network between your own devices, so nobody else on the internet can reach it. Every job (Refresh, Dig, Find more, Flip, Ask, Create, Revise) runs `claude` on the Mac with your Claude subscription. It writes research and drafts. It never posts or sends anything. Without Tailscale, the feed still opens on the Mac itself.

## Once per device

1. **Tailscale on the Mac.** Run `brew install --cask tailscale`, open Tailscale and sign in.
2. **Tailscale on the iPhone.** Install Tailscale from the App Store and sign in with the same account.
3. **HTTPS.** In the Tailscale admin console, under DNS, turn on MagicDNS and HTTPS certificates. Then the phone can use the microphone and install the page as an app.
4. **Voice on the Mac.** Saying what to change uses Whisper on the Mac, a model that turns speech in most languages into English text. The first time, it downloads about 3 GB, which takes longer than the phone waits. So download it once now in Terminal:

   ```
   say -o /tmp/hi.aiff "hello" && mlx_whisper /tmp/hi.aiff --model mlx-community/whisper-large-v3-mlx --task translate --output-dir /tmp
   ```

5. **Claude on the Mac uses the subscription.** Run `claude`, then `/status`. It should show your Claude plan, not an API key.

## Every time

1. In the repo, run `./feed serve`. If your data folder isn't `../scrollsitter-data`, set `FEED_DATA=/path/to/it` first.
2. It prints a link like `https://<your-mac>.ts.net/?t=…`. Open that link on the phone. The `?t=` part is the key; keep the link to yourself.
3. In Safari, tap Share, then **Add to Home Screen**. The home-screen app remembers the key.
4. The first time, the page asks who's reading. Pick your name or add it. Saves, seen cards and drafts are kept per person.

## Keep the Mac awake

The phone only works while the Mac is awake and `./feed serve` is running. Either:

- System Settings → Battery → Options → turn on **Prevent automatic sleeping on power adapter when the display is off**, or
- run it as `caffeinate -s ./feed serve`.

Closing the page or locking the phone doesn't stop a job. **Stopping `./feed serve` stops any Flip, Ask, Create or Revise that is still running**: its answer comes back through `./feed serve`, so with it stopped nothing would get saved. Tap it again once the feed is back. A Refresh, Dig or Find more keeps going and saves what it finds as it goes. While a Refresh left going like this is still inside its time window, the feed won't start a second one; it says when the running one started.

## If something's wrong

- **"Open the link with its key"**: open the link printed by `./feed serve` again.
- **"Can't reach the laptop"**: the Mac is asleep, offline or not running `./feed serve`, or Tailscale is off on the phone.
- **A job says it stopped with an error**: the message shows the end of what `claude` printed. Check `claude` is signed in (`/status`).
- **The key leaked**: delete `feed_token` from `credentials/config.json` in your data folder and restart `./feed serve`. It makes a new key, and the old links stop working.
