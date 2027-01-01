# Use the enhanced guide on Phoenix

[EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer) gives your TV guide working pictures. Phoenix can
use that guide, so the pictures show on the TV and in FetchTVWeb.

1. Run EPG-Art-Enhancer and [check it has the guide for your area](setup.md#better-pictures-and-show-details).
   Check that `http://<server>:5006/guide.xml` opens, which can take several minutes the first time.
2. Phoenix's TV menu only offers its built-in feeds, so set your address over SSH (change both addresses). The username is `root`, and the password is the one you
   chose when you set up Phoenix:

   ```bash
   ssh root@192.168.1.20 'cd /data/native-frontend && python3 -B -c "
   import xmltv
   store = xmltv.Store()
   settings = store.config()
   settings.update(url=\"http://192.168.1.10:5006/guide.xml\", mode=\"supplement\")
   store.save(settings)"'
   ```

3. On the TV, open **Settings › EPG settings** to see the result, and use **Channel mapping** for any channel without
   a guide.

`supplement` keeps the aerial guide as a fallback; use `only` for the XMLTV guide alone.

To go back, pick a built-in feed under **Settings › EPG settings › Feed**.

This uses Phoenix's own settings code, checked with build 70. A later Phoenix update could change it.

## IPTV channels from Dispatcharr

If Phoenix records channels from Dispatcharr, the
[Dispatcharr to Tvheadend relay](https://github.com/jinxo13/dispatcharr-tvheadend-relay) helps them start cleanly and
keep recording through a dropped stream.
