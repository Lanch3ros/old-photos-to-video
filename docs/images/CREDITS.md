# Image credits

The step-by-step images in the README were made by running this repository's own scripts on a
simulated phone shot of an album page. No family photo was used. The seven prints glued on that
page are public-domain photographs of Eleanor and Franklin D. Roosevelt, taken from Wikimedia Commons:

| Crop | Photograph | Date | Source | License |
|---|---|---|---|---|
| A1-001-1 | [Eleanor Roosevelt wearing her wedding dress in New York City](https://commons.wikimedia.org/wiki/File:Eleanor_Roosevelt_wearing_her_wedding_dress_in_New_York_City_-_NARA_-_195393.jpg) (Pach Brothers) | 20 January 1905 | U.S. National Archives, NAID 195393 | Public domain |
| A1-001-2 | [Franklin D. Roosevelt and Eleanor Roosevelt in Hyde Park](https://commons.wikimedia.org/wiki/File:Franklin_D._Roosevelt_and_Eleanor_Roosevelt_in_Hyde_Park_-_NARA_-_195434.jpg) | March 1905 | U.S. National Archives, NAID 195434 | Public domain |
| A1-001-3 | [Eleanor Roosevelt in her engagement portrait](https://commons.wikimedia.org/wiki/File:Eleanor_Roosevelt_in_her_engagement_portrait_-_NARA_-_196142.jpg) | 1904 | U.S. National Archives, NAID 196142 | Public domain |
| A1-001-4 | [Franklin Roosevelt, Assistant Secretary of the Navy](https://commons.wikimedia.org/wiki/File:Franklin_Roosevelt_Secretary_of_the_Navy_1913.jpg) | 1913 | Library of Congress, LC-USZ62-139636 | Public domain |
| A1-001-5 | [Franklin D. Roosevelt and Eleanor Roosevelt with Anna and baby James, formal portrait in Hyde Park](https://commons.wikimedia.org/wiki/File:Franklin_D._Roosevelt_and_Eleanor_Roosevelt_with_Anna_and_baby_James,_formal_portrait_in_Hyde_Park,_New_York_1908.jpg) | 1908 | Franklin D. Roosevelt Library | Public domain |
| A1-001-6 | [Franklin D. Roosevelt, Eleanor Roosevelt, and family in Washington, D.C.](https://commons.wikimedia.org/wiki/File:Franklin_D._Roosevelt,_Eleanor_Roosevelt,_and_family_in_Washington_Washington,_D.C_-_NARA_-_196850.jpg) | 12 June 1919 | U.S. National Archives, NAID 196850 | Public domain |
| A1-001-7 | [Franklin D. Roosevelt, Eleanor Roosevelt, John, and Sistie in Hyde Park](https://commons.wikimedia.org/wiki/File:Franklin_D._Roosevelt,_Eleanor_Roosevelt,_John,_and_Sistie_in_Hyde_Park,_New_York_-_NARA_-_196028.jpg) | 1931 | U.S. National Archives, NAID 196028 | Public domain |

## How the demo was made

- The scans are black and white. To look like real old prints, some were given a sepia, faded or
  magenta tint, a white border and a soft shadow, then laid on a dark album page on green paper,
  with a little perspective and uneven window light, as a 48 MP phone shot (`01-album-page.jpg`).
- `split_pages.py --debug` cut the prints out (`02-split.jpg`). It put the very faded engagement
  portrait in `_review` as possible blank paper; it was moved back by hand, as you would.
- `contact_sheet.py` (`03-contact-sheet.jpg`): the chapters, notes and A/C marks were set for the demo.
- `faces/restore.py` and `faces/before_after.py` (`04-before-after.jpg`), with the default settings.
- `faces/faces.py`, `faces/archive_faces.py` and `faces/archive_groups.py` grouped the faces
  (`05-face-groups.jpg`). Group 1 and group 2 were then named in a copy of `faces/group_names.py`.
- `faces/archive_names.py`, `archive/dates.py` and `archive/people.py` wrote the names, dates and
  descriptions into the photos (`06-names-and-search.jpg`). The dates and descriptions come from
  the archives' own captions above. The Spotlight output on the right is real (`mdfind`, `mdls`).
- The 1931 photo shows Eleanor Roosevelt too, but she was not grouped or named there: her face
  matched below the threshold, and it went to the review page instead. That is how it should work.

The Roosevelts appear here only as a well-known, freely licensed example of the same couple across
many years. This project has no connection to them or to the institutions above.
