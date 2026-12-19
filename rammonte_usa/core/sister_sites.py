"""Other websites built by DMWM, shown in the footer of every page.

To add a site, append one entry below — that is the only change needed;
the footer section (see ``templates/base.html``) renders the whole list.

Each entry is a mapping with:
``name``        the site's display name,
``url``         where the card links to (opens in a new tab),
``host``        the host shown on the card, and
``description`` one short line under the name (translatable).
"""

from django.utils.translation import gettext_lazy as _

SISTER_SITES = [
    {
        "name": "Fazakkir DMWM",
        "url": "https://www.fazakkirdmwm.com/",
        "host": "www.fazakkirdmwm.com",
        "description": _("Talks, orators and library from Fazakkir DMWM."),
    },
    {
        "name": "Moustarchidine DMWM",
        "url": "https://moustarchidine.org/",
        "host": "moustarchidine.org",
        "description": _("News, events and live broadcasts from Moustarchidine.org."),
    },
    {
        "name": "Re-écoute",
        "url": "https://reecoutes.com/",
        "host": "reecoutes.com",
        "description": _("Replay religious teachings in video and audio from Re-écoute."),
    },
]
