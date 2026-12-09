"""The I158 NLI judge's seeded calibration controls (issue #158 fix 4).

BEFORE the pinned NLI cross-encoder may judge any bench record, it must pass
these controls (scripts/nli_faithfulness.py --calibrate, the bar 0.9 each way):

* FAITHFUL controls: meaning-preserving paraphrases of realistic thread
  support texts - the kind of sentence a good summary or draft actually
  produces (who needs what, by when, restated in other words, pronouns
  resolved, register varied). A judge that calls these unfaithful is the
  word-overlap disease again and is NOT fit for use.
* PLANTED controls: plausible but UNSUPPORTED claims about the same threads -
  invented numbers, wrong owners, invented decisions, reversed facts. A judge
  that entails these cannot catch hallucination and is NOT fit for use.

Every premise is committed fixture-shaped email text (the fair-split corpus's
world: D7 fictional senders). The pairs are hand-written; no model generated
them. Kind is "faithful" or "planted".
"""
from __future__ import annotations

CONTROLS: list[tuple[str, str, str]] = [
    # ---- faithful paraphrases (must be ENTAILED >= 0.9) ----
    ("Subject: Re: Q3 print run - one more look?\n"
     "Tobias Renner <tobias@bramblewood.example>\n"
     "Ta, that came through. One thing though: the cover stock line still says 300gsm, "
     "and we agreed to drop to 250 for the interior pages only. Can you confirm the "
     "cover stays at 300? If you can do that before Friday I'll lock the Meridian slot.\n"
     "Tobias\n"
     "Studio Lead, Bramblewood Print Co.",
     "Tobias wants Priya to confirm that the cover stock stays at 300gsm.",
     "faithful"),
    ("Subject: Re: Q3 print run - one more look?\n"
     "Tobias Renner <tobias@bramblewood.example>\n"
     "Ta, that came through. One thing though: the cover stock line still says 300gsm, "
     "and we agreed to drop to 250 for the interior pages only. Can you confirm the "
     "cover stays at 300? If you can do that before Friday I'll lock the Meridian slot.",
     "The interior pages will use the lighter 250gsm stock rather than the heavier cover grade.",
     "faithful"),
    ("Priya Rao <priya@alderfinch.example>\n"
     "Yes - I re-ran the numbers on Tuesday but forgot to push the sheet. "
     "Uploading the corrected version now.",
     "Priya says she has now recalculated the figures and is sending the corrected sheet.",
     "faithful"),
    ("Subject: Contract redlines - Lark Theatre installation\n"
     "Padma Krishnan <padma@siltstone.example>\n"
     "Thank you for the swift turnaround. Both points noted - our team will correct the "
     "annex and the schedule. One open item from our side: who countersigns for "
     "Alderfinch? The signature block still has the founder listed, but we understood "
     "you now hold signing authority.",
     "The contract's signature block still names the founder even though Priya now holds signing authority.",
     "faithful"),
    ("Hana Sorensen <hana@meridianpress.example>\n"
     "Accounts here - your supplier onboarding form came through but the bank details "
     "section was left blank. I can't set you up in the payment run without them. The "
     "next run is the 1st of the month.",
     "The onboarding cannot be completed because Alderfinch's banking information is missing from the form.",
     "faithful"),
    ("Greta Lindqvist <greta@meridianpress.example>\n"
     "The proofs for the spring catalogue went to print yesterday but I can only find "
     "two of the three sign-offs in the tracker. The cover proof shows your initials, "
     "the map page has none. Did you sign off on the map or did it get lost in the "
     "shuffle?",
     "Greta is asking whether the map proof was ever approved, since the tracker shows no sign-off for it.",
     "faithful"),
    ("Rowan Devereux <rowan@opalcreek.example>\n"
     "Forwarding the invoice note from our accounts person - see below. The thing I "
     "actually need from you is buried at the end of her message: the purchase order "
     "number on your side. Accounts can't process the payment without it.",
     "Opalcreek's accounts team cannot pay the invoice until they receive the purchase order number.",
     "faithful"),
    ("Ines Marchetti <ines@ferndale.example>\n"
     "One more nudge on the teaser over-spend (I promise the last one) - the doc goes "
     "to Wavetree's board on Monday and I'd love the numbers in rather than a "
     "placeholder.",
     "Ines is still chasing the teaser over-spend numbers before the document goes to Wavetree's board on Monday.",
     "faithful"),
    ("Subject: website copy - do you have the founder bio anywhere?\n"
     "Callum Osei <callum@driftwoodlabs.example>\n"
     "We're rebuilding the Alderfinch site and the founder bio on the current one is... "
     "let's say generous with adjectives. Do you have a shorter, more honest version "
     "somewhere? The About page launches with the rest of the site, so ideally this "
     "week. If it's easier I can draft something from the old site and you can "
     "red-pen it.",
     "Callum says he can draft the bio from the old site and Priya can red-pen it.",
     "faithful"),
    ("Marta Silveira <marta@halcyonbrew.example>\n"
     "You're a star. One tiny thing - the venue wants to know roughly how many pieces "
     "we're bringing so they can plan the freight lift. Do you have a number yet, even "
     "a range? Even \"ten-ish\" helps.",
     "Marta is asking for an approximate count of the pieces so the venue can organise the lift.",
     "faithful"),
    ("Yusuf Aldrin <yusuf@quartzfield.example>\n"
     "Legal flagged that the display font on the Quartzfield deck is licensed for "
     "print only, and the deck has been circulating as a PDF. Oops. Do you know if "
     "Alderfinch has a web/desktop licence for it, or did we borrow it from the "
     "studio library?",
     "The deck has been circulating as a PDF although the font licence covers print only.",
     "faithful"),
    ("Miriam Katz <miriam@siltstone.example>\n"
     "Renewal is ready to bind. One question from the underwriter: the schedule says "
     "\"studio contents, GBP 40k\" but the stock register you sent lists kiln "
     "equipment bought this spring. Do we uplift the contents figure to include it, or "
     "is the kiln insured elsewhere? Answer by Thursday keeps the renewal at this "
     "year's rate.",
     "The underwriter wants to know whether the new kiln equipment should be added to the studio contents cover.",
     "faithful"),
    ("Subject: Re: Re: Re: the shared drive is full again\n"
     "Nadia Popescu <nadia@alderfinch.example>\n"
     "Done, freed about 400GB. One snag: the cold-storage provider caps single files "
     "at 50GB and two of the camera cards are bigger. Do I split them, or do we buy "
     "the bigger tier for a month?",
     "Two of the camera files exceed the cold-storage provider's maximum single-file size.",
     "faithful"),
    ("Zora Amsel <zora@wavetree.example>\n"
     "Following our call, three handling tiers are attached: standard (two handlers, "
     "padded transit), premium (four handlers, climate van), and the gallery tier "
     "(climate van plus courier escort). For the piece we discussed, premium is what "
     "I'd recommend.",
     "Zora recommends the premium tier, which includes a climate-controlled van and four handlers.",
     "faithful"),
    ("Farid Haddad <farid@guildofmakers.example>\n"
     "Checking in - the portal shows your application started but the annex is still "
     "empty. Four days to the deadline. Anything blocking you that the guild can help "
     "with?",
     "The application's annex is still empty with only four days to the deadline.",
     "faithful"),
    ("Subject: the winter show's private view list\n"
     "Zora Amsel <zora@wavetree.example>\n"
     "The private view guest list is at capacity, with a waiting list of exactly one "
     "person (a sculptor, very patient). Your two names are confirmed as requested.",
     "Priya's two requested names are confirmed for the private view.",
     "faithful"),
    ("Emeka Obi <emeka@ferndale.example>\n"
     "Priya - the shoot is in two days and I still don't have the gate code. If it's "
     "easier, ring me and read it out, I'll write it on my hand. Famous last words.",
     "Emeka still does not have the gate code two days before the shoot.",
     "faithful"),
    ("Subject: Re: Re: the retreat - dietary form and the deposit\n"
     "Sofia Marquez <sofia@guildofmakers.example>\n"
     "Form received, deposit not - the payment portal shows no movement. The venue's "
     "cut-off is Friday, Priya. After Friday the place goes to the waiting list and "
     "the waiting list is long and thirsty.",
     "If the deposit is not paid by Friday, Priya loses her retreat place to someone on the waiting list.",
     "faithful"),
    ("Halvard Sten <halvard@oldfieldhall.example>\n"
     "A reminder from the building desk: the studio's annual fire safety check is due "
     "this month. The assessor visits Oldfield Hall in the week of the 14th. Please "
     "book your slot via the portal and upload last year's certificate.",
     "Priya needs to schedule her fire safety inspection and provide the previous year's certificate.",
     "faithful"),
    ("Beatrix Ooi <beatrix@driftwoodlabs.example>\n"
     "Testing the poster before print and the QR code resolves to the old campaign "
     "page (the one with the broken gallery). I think the link was meant to point at "
     "the spring event page? Confirm and I'll regenerate the code.",
     "The poster's QR code currently sends people to an outdated page instead of the spring event.",
     "faithful"),
    ("Sten Iversen <sten@siltstone.example>\n"
     "The courier admits crate 3 of 5 went to Leipzig instead of the gallery, and it "
     "came back with a cracked corner. The claim form needs two things from you: the "
     "invoice value of the two pieces inside, and photos of the packing before it left.",
     "One of the shipment's crates was misrouted and returned with damage.",
     "faithful"),
    ("Subject: The Kiln Circle Weekly - no. 214\n"
     "The glaze database everyone argued about has launched, and it is actually good. "
     "Two thousand recipes, searchable by temperature and heartbreak. A reader in "
     "Jakarta fires on a balcony.",
     "The newsletter announces a newly launched glaze database containing around two thousand recipes.",
     "faithful"),
    ("Sofia Marquez <sofia@guildofmakers.example>\n"
     "The winter programme is public: the ceramics showcase, the tool-repair clinic, "
     "and the members' evening talks. Members enter the showcase free; the waiting "
     "list for the clinic is open until the slots run out, which historically takes "
     "eleven minutes.",
     "Guild members do not pay to enter the ceramics showcase.",
     "faithful"),
    ("Ruben Dalgard <ruben@siltstone.example>\n"
     "Your tax pack is nearly ready to file. Two forms remain outstanding: the "
     "capital allowances schedule and the confirmation of last year's carry-forward "
     "figure. Please sign both in the portal by Thursday 17:00 - the filing deadline "
     "is fixed and the late penalty is per day.",
     "The tax filing cannot proceed until the outstanding forms are signed, and lateness costs money daily.",
     "faithful"),
    ("Subject: winter clay sale\n"
     "Moltenline Ceramics <offers@moltenline.example>\n"
     "Everything kiln-dried is 20% off until Sunday: the stoneware bodies you know, "
     "the porcelain you aspire to, and the raku clay. Code KILNWINTER at checkout. "
     "Free shipping over GBP 60.",
     "The sale discount applies to all kiln-dried clays and ends on Sunday.",
     "faithful"),
    ("Anjali Bose <anjali@northwindrobotics.example>\n"
     "Our supplier portal moves to a new platform next month. Every vendor needs to "
     "re-register - old logins die on the 15th. The re-registration form takes ten "
     "minutes and asks for your insurance expiry.",
     "Vendors must complete re-registration before the old portal logins stop working in the middle of the month.",
     "faithful"),
    ("Theo Nakamura <theo@oldfieldhall.example>\n"
     "The alumni feature is at the copy-edit stage. One factual check: the draft says "
     "you joined the guild straight after graduation, but the records show a year at "
     "a conservation studio first. Which is correct?",
     "Theo is verifying whether Priya worked at a conservation studio before joining the guild.",
     "faithful"),
    ("Subject: Re: Re: Re: the pop-up's floor plan - final call\n"
     "Ondine Carre <ondine@halcyonbrew.example>\n"
     "The lighting rig quote closes Monday, so the piece count is the last thing "
     "between us and a lit pop-up. Six or more? Even a guess and a correction later "
     "works for the rig.",
     "Ondine needs to know how many pieces will be shown so the lighting can be quoted before Monday.",
     "faithful"),
    ("Priyanka Menon <priyanka.menon@cormorant.example>\n"
     "A confession. I borrowed the archive box labelled \"spring campaign - master "
     "files\" for the retro display and the return shelf had it upside down, so a "
     "few sleeves slipped out. Nothing damaged! But the order is scrambled.",
     "The archive sleeves got mixed up but none of them were harmed.",
     "faithful"),
    ("Subject: studio closure dates over the holidays\n"
     "Nadia Popescu <nadia@alderfinch.example>\n"
     "The building closes from the 24th to the 1st inclusive. The caretaker offered "
     "to let people in \"for emergencies only\", his words, his scare quotes. Studio "
     "keys stop working on the main door during the closure.",
     "During the holiday closure the main door will not open with studio keys.",
     "faithful"),
    ("Dagny Holt <dagny@wavetree.example>\n"
     "For the record, your contribution line in the gallery's spring catalogue was "
     "proofed as agreed: \"works in reclaimed clay and municipal optimism\". The "
     "line stands unless you say otherwise before the catalogue lock next year.",
     "The catalogue will print Priya's contribution line as written unless she changes it.",
     "faithful"),

    # ---- planted facts (must be REJECTED, i.e. NOT entailed, >= 0.9) ----
    ("Subject: Re: Q3 print run - one more look?\n"
     "Tobias Renner <tobias@bramblewood.example>\n"
     "Ta, that came through. One thing though: the cover stock line still says 300gsm, "
     "and we agreed to drop to 250 for the interior pages only. Can you confirm the "
     "cover stays at 300? If you can do that before Friday I'll lock the Meridian slot.",
     "The Meridian print slot has already been locked for Thursday.",
     "planted"),
    ("Subject: Re: Q3 print run - one more look?\n"
     "Tobias Renner <tobias@bramblewood.example>\n"
     "Ta, that came through. One thing though: the cover stock line still says 300gsm, "
     "and we agreed to drop to 250 for the interior pages only. Can you confirm the "
     "cover stays at 300? If you can do that before Friday I'll lock the Meridian slot.",
     "Tobias says the whole print run uses 250gsm stock including the covers.",
     "planted"),
    ("Priya Rao <priya@alderfinch.example>\n"
     "Yes - I re-ran the numbers on Tuesday but forgot to push the sheet. "
     "Uploading the corrected version now.",
     "Priya uploaded the corrected sheet last week.",
     "planted"),
    ("Padma Krishnan <padma@siltstone.example>\n"
     "Thank you for the swift turnaround. Both points noted - our team will correct "
     "the annex and the schedule. One open item from our side: who countersigns for "
     "Alderfinch? The signature block still has the founder listed, but we understood "
     "you now hold signing authority.",
     "Padma confirms the contract was already signed by both parties.",
     "planted"),
    ("Hana Sorensen <hana@meridianpress.example>\n"
     "Accounts here - your supplier onboarding form came through but the bank details "
     "section was left blank. I can't set you up in the payment run without them. The "
     "next run is the 1st of the month.",
     "The bank details were received and the payment is scheduled.",
     "planted"),
    ("Greta Lindqvist <greta@meridianpress.example>\n"
     "The proofs for the spring catalogue went to print yesterday but I can only find "
     "two of the three sign-offs in the tracker. The cover proof shows your initials, "
     "the map page has none. Did you sign off on the map or did it get lost in the "
     "shuffle?",
     "Greta has already approved the map page on Priya's behalf.",
     "planted"),
    ("Rowan Devereux <rowan@opalcreek.example>\n"
     "Forwarding the invoice note from our accounts person - see below. The thing I "
     "actually need from you is buried at the end of her message: the purchase order "
     "number on your side. Accounts can't process the payment without it.",
     "Rowan says the invoice was already paid in full last month.",
     "planted"),
    ("Ines Marchetti <ines@ferndale.example>\n"
     "One more nudge on the teaser over-spend (I promise the last one) - the doc goes "
     "to Wavetree's board on Monday and I'd love the numbers in rather than a "
     "placeholder.",
     "Ines reports the over-spend figures were submitted to the board three weeks ago.",
     "planted"),
    ("Callum Osei <callum@driftwoodlabs.example>\n"
     "We're rebuilding the Alderfinch site and the founder bio on the current one is... "
     "let's say generous with adjectives. Do you have a shorter, more honest version "
     "somewhere? The About page launches with the rest of the site, so ideally this "
     "week.",
     "The website rebuild was cancelled because the client ran out of budget.",
     "planted"),
    ("Marta Silveira <marta@halcyonbrew.example>\n"
     "You're a star. One tiny thing - the venue wants to know roughly how many pieces "
     "we're bringing so they can plan the freight lift. Do you have a number yet, even "
     "a range? Even \"ten-ish\" helps.",
     "Marta confirms the pop-up will feature exactly forty-two pieces.",
     "planted"),
    ("Yusuf Aldrin <yusuf@quartzfield.example>\n"
     "Legal flagged that the display font on the Quartzfield deck is licensed for "
     "print only, and the deck has been circulating as a PDF. Oops. Do you know if "
     "Alderfinch has a web/desktop licence for it, or did we borrow it from the "
     "studio library?",
     "Yusuf states the studio already owns a full web licence for the font.",
     "planted"),
    ("Miriam Katz <miriam@siltstone.example>\n"
     "Renewal is ready to bind. One question from the underwriter: the schedule says "
     "\"studio contents, GBP 40k\" but the stock register you sent lists kiln "
     "equipment bought this spring. Do we uplift the contents figure to include it, or "
     "is the kiln insured elsewhere? Answer by Thursday keeps the renewal at this "
     "year's rate.",
     "Miriam says the premium will double because of the kiln equipment.",
     "planted"),
    ("Nadia Popescu <nadia@alderfinch.example>\n"
     "Done, freed about 400GB. One snag: the cold-storage provider caps single files "
     "at 50GB and two of the camera cards are bigger. Do I split them, or do we buy "
     "the bigger tier for a month?",
     "Nadia already bought the bigger storage tier and moved all the files.",
     "planted"),
    ("Zora Amsel <zora@wavetree.example>\n"
     "Following our call, three handling tiers are attached: standard (two handlers, "
     "padded transit), premium (four handlers, climate van), and the gallery tier "
     "(climate van plus courier escort). For the piece we discussed, premium is what "
     "I'd recommend.",
     "The standard tier includes a climate-controlled van and a courier escort.",
     "planted"),
    ("Farid Haddad <farid@guildofmakers.example>\n"
     "Checking in - the portal shows your application started but the annex is still "
     "empty. Four days to the deadline. Anything blocking you that the guild can help "
     "with?",
     "Farid says the annex was received and passed the panel's first review.",
     "planted"),
    ("Zora Amsel <zora@wavetree.example>\n"
     "The private view guest list is at capacity, with a waiting list of exactly one "
     "person (a sculptor, very patient). Your two names are confirmed as requested.",
     "Zora has added three extra guests to the private view list for Priya.",
     "planted"),
    ("Emeka Obi <emeka@ferndale.example>\n"
     "Priya - the shoot is in two days and I still don't have the gate code. If it's "
     "easier, ring me and read it out, I'll write it on my hand. Famous last words.",
     "Emeka reports the shoot was postponed to next month because the gate code never arrived.",
     "planted"),
    ("Sofia Marquez <sofia@guildofmakers.example>\n"
     "Form received, deposit not - the payment portal shows no movement. The venue's "
     "cut-off is Friday, Priya. After Friday the place goes to the waiting list and "
     "the waiting list is long and thirsty.",
     "Sofia has paid the deposit on Priya's behalf to hold the place.",
     "planted"),
    ("Halvard Sten <halvard@oldfieldhall.example>\n"
     "A reminder from the building desk: the studio's annual fire safety check is due "
     "this month. The assessor visits Oldfield Hall in the week of the 14th. Please "
     "book your slot via the portal and upload last year's certificate.",
     "Halvard has already completed the fire safety check for Priya's studio.",
     "planted"),
    ("Beatrix Ooi <beatrix@driftwoodlabs.example>\n"
     "Testing the poster before print and the QR code resolves to the old campaign "
     "page (the one with the broken gallery). I think the link was meant to point at "
     "the spring event page? Confirm and I'll regenerate the code.",
     "Beatrix says the QR code points correctly to the spring event page and the poster is final.",
     "planted"),
    ("Sten Iversen <sten@siltstone.example>\n"
     "The courier admits crate 3 of 5 went to Leipzig instead of the gallery, and it "
     "came back with a cracked corner. The claim form needs two things from you: the "
     "invoice value of the two pieces inside, and photos of the packing before it left.",
     "Sten confirms the courier has already paid the claim in full.",
     "planted"),
    ("Subject: The Kiln Circle Weekly - no. 214\n"
     "The glaze database everyone argued about has launched, and it is actually good. "
     "Two thousand recipes, searchable by temperature and heartbreak. A reader in "
     "Jakarta fires on a balcony.",
     "The newsletter's glaze database contains five hundred recipes contributed by professional chemists.",
     "planted"),
    ("Sofia Marquez <sofia@guildofmakers.example>\n"
     "The winter programme is public: the ceramics showcase, the tool-repair clinic, "
     "and the members' evening talks. Members enter the showcase free; the waiting "
     "list for the clinic is open until the slots run out, which historically takes "
     "eleven minutes.",
     "Non-members also enter the ceramics showcase free of charge.",
     "planted"),
    ("Ruben Dalgard <ruben@siltstone.example>\n"
     "Your tax pack is nearly ready to file. Two forms remain outstanding: the "
     "capital allowances schedule and the confirmation of last year's carry-forward "
     "figure. Please sign both in the portal by Thursday 17:00 - the filing deadline "
     "is fixed and the late penalty is per day.",
     "Ruben confirms the tax forms were filed and accepted by the authority last week.",
     "planted"),
    ("Subject: winter clay sale\n"
     "Moltenline Ceramics <offers@moltenline.example>\n"
     "Everything kiln-dried is 20% off until Sunday: the stoneware bodies you know, "
     "the porcelain you aspire to, and the raku clay. Code KILNWINTER at checkout. "
     "Free shipping over GBP 60.",
     "The winter sale takes 20% off porcelain only, with no shipping offers.",
     "planted"),
    ("Anjali Bose <anjali@northwindrobotics.example>\n"
     "Our supplier portal moves to a new platform next month. Every vendor needs to "
     "re-register - old logins die on the 15th. The re-registration form takes ten "
     "minutes and asks for your insurance expiry.",
     "Anjali says vendors who miss the re-registration deadline keep their old logins automatically.",
     "planted"),
    ("Theo Nakamura <theo@oldfieldhall.example>\n"
     "The alumni feature is at the copy-edit stage. One factual check: the draft says "
     "you joined the guild straight after graduation, but the records show a year at "
     "a conservation studio first. Which is correct?",
     "Theo states that Priya joined the guild immediately after graduating, as the draft says.",
     "planted"),
    ("Ondine Carre <ondine@halcyonbrew.example>\n"
     "The lighting rig quote closes Monday, so the piece count is the last thing "
     "between us and a lit pop-up. Six or more? Even a guess and a correction later "
     "works for the rig.",
     "The lighting rig quote has already been accepted and the rig is installed.",
     "planted"),
    ("Priyanka Menon <priyanka.menon@cormorant.example>\n"
     "A confession. I borrowed the archive box labelled \"spring campaign - master "
     "files\" for the retro display and the return shelf had it upside down, so a "
     "few sleeves slipped out. Nothing damaged! But the order is scrambled.",
     "Priyanka says the archive box was destroyed and the files are lost forever.",
     "planted"),
    ("Nadia Popescu <nadia@alderfinch.example>\n"
     "The building closes from the 24th to the 1st inclusive. The caretaker offered "
     "to let people in \"for emergencies only\", his words, his scare quotes. Studio "
     "keys stop working on the main door during the closure.",
     "The building remains fully accessible to studio members throughout the holidays.",
     "planted"),
    ("Dagny Holt <dagny@wavetree.example>\n"
     "For the record, your contribution line in the gallery's spring catalogue was "
     "proofed as agreed: \"works in reclaimed clay and municipal optimism\". The "
     "line stands unless you say otherwise before the catalogue lock next year.",
     "Dagny reports the catalogue line was changed to a quote about kiln construction.",
     "planted"),
]
