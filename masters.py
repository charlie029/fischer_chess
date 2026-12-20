"""World Tour: masters around the world give requests that normal training completes.

Nothing here changes how puzzles or battles work. Every request is counted from rows those features
already write, and only activity at or after the moment the player accepted the request counts, so
history cannot complete anything and a wrong answer or a lost battle takes nothing away.

A request is one of several kinds (see KINDS). Puzzle kinds count distinct puzzles solved correctly
without a hint that the player had not already solved before accepting. The `filter` kind counts only
Lichess puzzles (the ones Puzzle Battles serve) that match the same filters as the battle page: rating,
game phase, endgame type, master games, opening, tactic, goal. The player holds at most
MAX_ACTIVE requests at once. Finishing a request pays its reward exactly once (the completed_at
guard in the UPDATE is the once-only latch). Finishing both of a master's requests earns that
master's passport seal (tour_stamps' primary key is its guard). A master gives exactly one prize: the
second request pays it, together with the seal. The first request pays nothing.

Some masters are hidden. They show as a "?" on the map with a hint until the player's own training
unlocks them (the `hidden` field): seals, flawless wins, deep thinking, or a Puzzle Battle rating tier
(RATING_TIERS). Unlock conditions only ever grow, so they are computed, not stored.
"""

import json
import random
import sqlite3
from datetime import datetime, timezone

import core_tactics
import partner
import puzzle_filters
from pokedex import LEGENDARY, NAMES, RARE, local_today, sprite

MAX_ACTIVE = 3
_FMT = "%Y-%m-%d %H:%M:%S"    # SQLite CURRENT_TIMESTAMP format, so times compare as text

KINDS = {"puzzles", "firsttry", "tactic", "battles", "flawless", "days", "deep", "mix", "filter", "fast", "streak", "import", "homework", "report"}
REWARD_TYPES = {"catch", "foods", "rare", "double", "cash"}

# Real-world requests are for particular players. These usernames (any case) see the real-world request;
# every other player sees its `alt` request in the same slot. Edit here to change who gets what.
ALEX = ("alex", "ak47")
BOBBY = ("bobby", "bobhill67")
CASH_CENTS = 100       # the $1 prize of a real-world request. A parent pays it; the app never moves money.

# A "report" request is something done away from the screen. The player taps "I did it" and a parent
# confirms with the PIN, the same way as homework. It pays $1 instead of the master's Pokémon prize.
REPORTS = {"tournament": "Play in a chess tournament", "chesscom": "Play in a chess.com tournament",
           "python": "Complete a Python program", "gym": "Do gym training"}


def _req(kind, n, tactic=None, **extra):
    return {"kind": kind, "n": n, "tactic": tactic, **extra}


def F(n, **flt):
    """Solve n Lichess puzzles that match a battle-page filter (min_elo, phase, endgame, source, goal, opening, core)."""
    return _req("filter", n, filter=flt)


def FAST(n, secs):
    """Solve n puzzles on the first try, each in under `secs` seconds."""
    return _req("fast", n, secs=secs)


def STREAK(n):
    """Solve n puzzles in a row on the first try, without a hint."""
    return _req("streak", n)


def HOMEWORK(n, subject):
    """Finish `subject` homework for n weeks (one report a week). The player says so and a parent confirms with the PIN."""
    return _req("homework", n, subject=subject)


def IMPORT_GAMES(n):
    """Import n new games (Chess.com or a PGN). No analysis needed."""
    return _req("import", n)


def REPORT(what, only=None, alt=None):
    """Do `what` (a key of REPORTS) away from the screen. A parent confirms it, and it pays $1. With `only`
    (usernames), other players get the `alt` request in the same slot instead."""
    return _req("report", 1, what=what, only=only, alt=alt, prize="cash")


def _m(key, name, field, place, lat, lon, fact, say, requests, pool, food, hidden=None):
    """pool: Pokémon the master's prize can come from. food: (tactic, size) that a food-pack prize is built around."""
    return {"key": key, "name": name, "field": field, "place": place, "lat": lat, "lon": lon, "fact": fact,
            "say": say, "requests": requests, "pool": pool, "food": food, "hidden": hidden}


# Masters are configuration. Names, places, counts and rewards are product proposals.
MASTERS = [
    _m("fischer", "Bobby Fischer", "Chess", "Chicago, USA", 41.8781, -87.6298,
       "Bobby Fischer was born in Chicago in 1943 and became world chess champion in 1972.",
       "Show me you can find the best move.", [F(3, min_elo=1900), F(3, source="masterVsMaster")],
       [52, 81, 109, 100], ("fork", "small")),
    _m("capablanca", "José Raúl Capablanca", "Chess", "Havana, Cuba", 23.1136, -82.3666,
       "Capablanca was born in Havana in 1888. He was world champion and played so simply and clearly that chess looked easy.",
       "Keep it simple. Spot the pins.", [F(4, phase="endgame"), F(3, endgame="rookEndgame")],
       [116, 54, 98, 114], ("pin", "small")),
    _m("tal", "Mikhail Tal", "Chess", "Riga, Latvia", 56.9496, 24.1052,
       "Mikhail Tal, the Magician from Riga, won the world title in 1960 at age 23 with wild attacks.",
       "Forks are my favorite trick.", [F(4, goal="crushing"), FAST(4, 20)],
       [124, 87, 131, 86], ("fork", "small")),
    _m("anand", "Viswanathan Anand", "Chess", "Chennai, India", 13.0827, 80.2707,
       "Viswanathan Anand grew up in Chennai, became a five-time world champion and made chess hugely popular in India.",
       "Fast and accurate. That is the way.", [FAST(5, 15), REPORT("chesscom")],
       [37, 77, 126, 4], ("general", "small")),
    _m("hou", "Hou Yifan", "Chess", "Xinghua, China", 32.9333, 119.8333,
       "Hou Yifan was born in Xinghua and became the youngest Women's World Chess Champion at age 16.",
       "Think before you move.", [F(3, endgame="pawnEndgame"), REPORT("tournament")],
       [69, 70, 43, 102], ("pin", "medium")),
    _m("cleopatra", "Cleopatra", "Queen of Egypt", "Alexandria, Egypt", 31.2001, 29.9187,
       "Cleopatra ruled Egypt from Alexandria. She was a clever leader who spoke many languages.",
       "A good ruler never stops learning.", [IMPORT_GAMES(1), F(4, phase="opening")],
       [27, 50, 104, 105], ("general", "small")),
    _m("mandela", "Nelson Mandela", "Peacemaker", "Mvezo, South Africa", -31.9565, 28.3988,
       "Nelson Mandela was born in the village of Mvezo in 1918. He worked for fairness for everyone and became South Africa's president.",
       "Keep going, even when it is hard.", [STREAK(3), IMPORT_GAMES(2)],
       [111, 128, 115, 84], ("general", "small")),
    _m("ramanujan", "Srinivasa Ramanujan", "Mathematician", "Erode, India", 11.3410, 77.7172,
       "Srinivasa Ramanujan was born in Erode in 1887. He taught himself and found amazing patterns in numbers.",
       "Patterns are everywhere. Look closely.", [F(4, goal="mate"), HOMEWORK(1, "math")],
       [63, 96, 79, 64], ("skewer", "small")),
    _m("hokusai", "Katsushika Hokusai", "Artist", "Edo (Tokyo), Japan", 35.6762, 139.6503,
       "Hokusai painted The Great Wave off Kanagawa and kept getting better at drawing until he was almost 90.",
       "Practice a little every day.", [F(4, core="fork"), F(4, phase="middlegame")],
       [129, 118, 54, 72], ("discovered", "small")),
    _m("leonardo", "Leonardo da Vinci", "Artist and inventor", "Vinci, Italy", 43.7867, 10.9253,
       "Leonardo da Vinci was born near Vinci in 1452. He painted the Mona Lisa and sketched flying machines.",
       "Look at it from every side.", [F(4, core="pin"), F(4, source="master")],
       [132, 137, 133, 122], ("fork", "medium")),
    _m("curie", "Marie Curie", "Scientist", "Warsaw, Poland", 52.2297, 21.0122,
       "Marie Curie was born in Warsaw. She was the first person to win Nobel Prizes in two different sciences.",
       "Careful work, one step at a time.", [HOMEWORK(1, "french"), IMPORT_GAMES(2)],
       [25, 100, 81, 125], ("general", "medium")),
    _m("kjohnson", "Katherine Johnson", "Mathematician at NASA", "White Sulphur Springs, USA", 37.7940, -80.2979,
       "Katherine Johnson grew up in West Virginia. She did the math for NASA's first trips to space.",
       "Check your work. Then check it again.", [STREAK(4), HOMEWORK(1, "math")],
       [12, 16, 21, 17], ("general", "small")),
    _m("kahlo", "Frida Kahlo", "Painter", "Coyoacán, Mexico", 19.3467, -99.1617,
       "Frida Kahlo was born and lived in Coyoacán, in Mexico City. She painted bold, colorful self-portraits.",
       "Find the piece with nowhere to go.", [F(3, core="trapped"), IMPORT_GAMES(1)],
       [46, 43, 102, 114], ("trapped", "small")),
    _m("santos", "Alberto Santos-Dumont", "Aviator", "Palmira, Brazil", -21.4586, -43.5469,
       "Alberto Santos-Dumont was born in Brazil in 1873. He built airships and flew one of the first airplanes in Paris.",
       "Dream big. Then build it.", [F(4, phase="middlegame"), HOMEWORK(1, "french")],
       [21, 16, 83, 84], ("general", "small")),
    _m("hillary", "Edmund Hillary", "Explorer", "Auckland, New Zealand", -36.8485, 174.7633,
       "Edmund Hillary, from Auckland, was one of the first two people to reach the top of Mount Everest in 1953.",
       "Big mountains, one step at a time.", [F(2, min_elo=2000), REPORT("gym", only=BOBBY, alt=F(5, phase="endgame"))],
       [90, 86, 87, 91], ("general", "medium")),
    # Hidden chess masters: they unlock from the player's own training (the `hidden` field).
    _m("rozman", "Levy Rozman", "Chess teacher", "Brooklyn, USA", 40.6782, -73.9442,
       "Levy Rozman, known as GothamChess, teaches chess to millions of people online from New York City.",
       "Welcome to the club. Let us train.", [F(4, core="hanging"), IMPORT_GAMES(2)],
       [39, 52, 108, 143], ("hanging", "medium"),
       hidden={"kind": "seals", "n": 3, "hint": "Earn 3 passport seals."}),
    _m("nakamura", "Hikaru Nakamura", "Chess", "Hirakata, Japan", 34.8143, 135.6495,
       "Hikaru Nakamura was born in Hirakata, Japan. He became a grandmaster at 15 and is famous for lightning-fast chess.",
       "Speed matters. Accuracy matters more.", [FAST(5, 10), STREAK(6)],
       [106, 107, 66, 67], ("general", "medium"),
       hidden={"kind": "flawless", "n": 3, "hint": "Win 3 Puzzle Battles without losing any HP."}),
    _m("ding", "Ding Liren", "Chess", "Wenzhou, China", 27.9938, 120.6994,
       "Ding Liren, from Wenzhou, won the world title in 2023 and once played over 100 games in a row without a loss.",
       "Stay calm. Take your time.", [STREAK(5), F(3, endgame="knightEndgame")],
       [64, 97, 122, 96], ("general", "medium"),
       hidden={"kind": "deep", "n": 10, "hint": "Solve 10 puzzles on the first try after thinking for 10 seconds or more."}),
    _m("kasparov", "Garry Kasparov", "Chess", "Baku, Azerbaijan", 40.4093, 49.8671,
       "Garry Kasparov was born in Baku in 1963 and became the youngest undisputed world champion, at age 22.",
       "Only the bold move up.", [F(3, opening="Sicilian_Defense"), F(2, source="superGM")],
       [126, 59, 58, 78], ("skewer", "large"),
       hidden={"kind": "seals", "n": 8, "hint": "Earn 8 passport seals."}),
    _m("carlsen", "Magnus Carlsen", "Chess", "Tønsberg, Norway", 59.2675, 10.4076,
       "Magnus Carlsen was born in Tønsberg and became a grandmaster at 13. He was world champion from 2013 to 2023.",
       "You made it. Show me your best.", [F(3, min_elo=2000), F(4, endgame="rookEndgame")],
       [147, 148, 131, 142], ("fork", "large"),
       hidden={"kind": "elite", "n": 4,
               "hint": "Earn the seals of Kasparov, Ding Liren and Hikaru Nakamura, and catch a legendary Pokémon.",
               "needs": ["kasparov", "ding", "nakamura"]}),
    # Added in v1.11.0: more chess greats, scientists, artists, explorers and places of interest.
    _m("morphy", "Paul Morphy", "Chess", "New Orleans, USA", 29.9511, -90.0715,
       "Paul Morphy of New Orleans beat the best players in America and Europe in 1858, when he was only 21.",
       "Grab every piece that is left hanging.", [F(3, opening="Italian_Game"), F(4, goal="mate")],
       [92, 93, 94, 63], ("hanging", "small")),
    _m("euwe", "Max Euwe", "Chess", "Amsterdam, Netherlands", 52.3676, 4.9041,
       "Max Euwe was a math teacher from Amsterdam. He became world chess champion in 1935.",
       "Slow and steady wins the game.", [F(3, endgame="queenRookEndgame"), STREAK(4)],
       [54, 55, 79, 80], ("general", "small")),
    _m("polgar", "Judit Polgár", "Chess", "Budapest, Hungary", 47.4979, 19.0402,
       "Judit Polgár grew up in Budapest and became a grandmaster at 15, younger than Bobby Fischer had been.",
       "Look for the fork before your opponent does.", [F(4, core="fork"), F(3, opening="Ruy_Lopez")],
       [124, 35, 36, 39], ("fork", "medium")),
    _m("lasker", "Emanuel Lasker", "Chess", "Barlinek, Poland", 52.9906, 15.1957,
       "Emanuel Lasker was born in a small town then called Berlinchen. He was world champion for 27 years, longer than anyone.",
       "Fight for every game.", [F(4, source="master"), IMPORT_GAMES(2)],
       [143, 131, 138, 140], ("general", "medium")),
    _m("alekhine", "Alexander Alekhine", "Chess", "Moscow, Russia", 55.7558, 37.6173,
       "Alexander Alekhine was born in Moscow. He won the world title in 1927 and could play chess without looking at a board.",
       "Open the line and let the piece behind it attack.", [F(3, core="discovered"), F(3, opening="French_Defense")],
       [41, 42, 48, 49], ("discovered", "small")),
    _m("einstein", "Albert Einstein", "Physicist", "Ulm, Germany", 48.4011, 9.9876,
       "Albert Einstein was born in Ulm in 1879. His ideas about space, time and gravity changed science.",
       "Imagination is more important than knowledge.", [STREAK(5), HOMEWORK(1, "math")],
       [81, 82, 100, 101], ("general", "medium")),
    _m("gandhi", "Mahatma Gandhi", "Peaceful leader", "Porbandar, India", 21.6417, 69.6293,
       "Mohandas Gandhi was born in Porbandar in 1869. He led India's fight for independence without using violence.",
       "Little steps, every day, add up.", [F(3, phase="endgame"), IMPORT_GAMES(1)],
       [39, 40, 113, 108], ("general", "small")),
    _m("mozart", "Wolfgang Amadeus Mozart", "Composer", "Salzburg, Austria", 47.8095, 13.0550,
       "Mozart was born in Salzburg in 1756. He wrote his first music when he was five years old.",
       "Practice makes it sound easy.", [FAST(4, 20), F(2, opening="Philidor_Defense")],
       [16, 17, 18, 21, 22], ("general", "small")),
    _m("earhart", "Amelia Earhart", "Pilot", "Atchison, USA", 39.5631, -95.1216,
       "Amelia Earhart grew up in Atchison, Kansas. In 1932 she became the first woman to fly alone across the Atlantic Ocean.",
       "Think carefully, then take off.", [F(3, min_elo=1800), FAST(4, 15)],
       [21, 22, 83, 84, 85], ("skewer", "small")),
    _m("lovelace", "Ada Lovelace", "Mathematician", "London, UK", 51.5074, -0.1278,
       "Ada Lovelace lived in London in the 1800s. She wrote notes about a machine that could follow instructions, an early idea of a computer.",
       "Use many different ideas together.", [F(4, core="pin"), REPORT("python", only=ALEX, alt=HOMEWORK(1, "math"))],
       [137, 81, 82, 101], ("pin", "small")),
    # Places of interest: the same kind of stop, but a place instead of a person.
    _m("giza", "Great Pyramid of Giza", "Wonder of the world", "Giza, Egypt", 29.9792, 31.1342,
       "The Great Pyramid of Giza was built about 4,500 years ago for the pharaoh Khufu.",
       "Build your skill one block at a time.", [F(3, endgame="pawnEndgame"), IMPORT_GAMES(1)],
       [27, 28, 50, 51], ("general", "medium")),
    _m("tajmahal", "Taj Mahal", "Wonder of the world", "Agra, India", 27.1751, 78.0421,
       "The Taj Mahal in Agra was built of white marble by Emperor Shah Jahan, in memory of his wife.",
       "Beautiful things take patience.", [F(3, opening="Queens_Gambit_Declined"), STREAK(4)],
       [37, 38, 77, 78], ("general", "small")),
    _m("machupicchu", "Machu Picchu", "Wonder of the world", "Cusco Region, Peru", -13.1631, -72.5450,
       "Machu Picchu is a city of the Inca, built high in the Andes mountains around the year 1450.",
       "Climb carefully. Watch for traps.", [F(3, endgame="knightEndgame"), FAST(3, 25)],
       [74, 75, 76, 95], ("trapped", "small")),
    _m("greatwall", "Great Wall of China", "Wonder of the world", "Badaling, China", 40.3599, 116.0202,
       "The Great Wall of China is a long line of walls and towers, built over many centuries. Badaling is the section near Beijing.",
       "A long road is walked one step at a time.", [F(3, endgame="rookEndgame"), F(3, opening="Caro-Kann_Defense")],
       [95, 111, 112, 142], ("general", "medium")),
    _m("sydney", "Sydney Opera House", "Famous building", "Sydney, Australia", -33.8568, 151.2153,
       "The Sydney Opera House opened in 1973. Its white roof looks like sails or seashells.",
       "Every great show starts with a good first move.", [F(3, opening="English_Opening"), F(3, core="skewer")],
       [116, 117, 118, 119, 98], ("general", "small")),
    _m("eiffel", "Eiffel Tower", "Famous building", "Paris, France", 48.8584, 2.2945,
       "The Eiffel Tower in Paris was finished in 1889. At 330 meters tall, it was the tallest building in the world for 41 years.",
       "See the whole picture from the top.", [F(3, opening="Scandinavian_Defense"), HOMEWORK(1, "french")],
       [25, 26, 81, 82], ("fork", "medium")),
    _m("colosseum", "Colosseum", "Wonder of the world", "Rome, Italy", 41.8902, 12.4922,
       "The Colosseum in Rome opened in the year 80. It had seats for about 50,000 people.",
       "Step into the arena.", [F(3, source="masterVsMaster"), STREAK(5)],
       [56, 57, 66, 67, 68], ("skewer", "small")),
    _m("christ", "Christ the Redeemer", "Famous statue", "Rio de Janeiro, Brazil", -22.9519, -43.2105,
       "Christ the Redeemer stands on Corcovado mountain above Rio de Janeiro. It was finished in 1931.",
       "Stand tall, arms open, ready for anything.", [F(3, opening="Indian_Defense"), IMPORT_GAMES(2)],
       [60, 61, 62, 129], ("general", "small")),
]
# Longer descriptions: (story, "Did you know?"). Shown in the panel under the short fact.
ABOUT = {
    "fischer": ("Bobby Fischer was born in Chicago and grew up in Brooklyn. He became a grandmaster at 15, the youngest ever at that time. In 1972 he beat Boris Spassky in Iceland and ended 24 years of Soviet world champions.",
                "The 1972 match was followed on TV around the world."),
    "capablanca": ("Capablanca learned chess at age four by watching his father play. He was world champion from 1921 to 1927 and played so cleanly that he lost almost no games for years.",
                   "Fans called him the Chess Machine."),
    "tal": ("Mikhail Tal loved sacrificing pieces to attack the king and made the board explode with tricks. He won the world title in 1960 at 23, the youngest champion up to that time.",
            "He was nicknamed the Magician from Riga."),
    "anand": ("Viswanathan Anand became India's first grandmaster in 1988. He is known for playing very fast, which earned him the nickname Lightning Kid, and he later won the world title.",
              "His success inspired many young players in India to take up chess."),
    "hou": ("Hou Yifan became a grandmaster at 14, one of the youngest ever. She won the Women's World Championship four times and also found time to study at university.",
            "She won her first Women's World Championship at 16."),
    "cleopatra": ("Cleopatra VII was the last active queen of ancient Egypt. She ruled from the busy port city of Alexandria and is said to be the first in her family in generations to learn the Egyptian language.",
                  "Alexandria had a giant lighthouse, one of the Seven Wonders of the ancient world."),
    "mandela": ("Nelson Mandela spent 27 years in prison for standing up against unfair laws. After he was freed in 1990, he helped end apartheid and became South Africa's president in 1994.",
                "He won the Nobel Peace Prize in 1993."),
    "ramanujan": ("Srinivasa Ramanujan grew up in a small town in India and taught himself advanced math from a book. In 1914 he traveled to Cambridge, England, to work with the mathematician G. H. Hardy.",
                  "Hardy once rode in a taxi numbered 1729. Ramanujan said it was the smallest number that is a sum of two cubes in two different ways."),
    "hokusai": ("Hokusai made thousands of drawings and prints in Japan. His picture The Great Wave off Kanagawa is one of the most famous artworks in the world.",
                "He wrote that he hoped to keep getting better as an artist until he was 110."),
    "leonardo": ("Leonardo da Vinci painted the Mona Lisa and The Last Supper. He also filled notebooks with sketches of flying machines, bridges and the human body.",
                 "He wrote many notes backwards, so you need a mirror to read them."),
    "curie": ("Marie Curie studied radioactivity. She won the Nobel Prize in Physics in 1903 and the Nobel Prize in Chemistry in 1911.",
              "She discovered two new elements and named one, polonium, after her home country of Poland."),
    "kjohnson": ("Katherine Johnson started college at 15. At NASA she worked out flight paths for spacecraft, including the 1961 flight of Alan Shepard, the first American in space.",
                 "Before his 1962 orbit, astronaut John Glenn asked her to double-check the computer's numbers."),
    "kahlo": ("Frida Kahlo painted bold, colorful pictures, many of them self-portraits. She lived in the Blue House in Coyoacán, which is now a museum.",
              "She kept pets, including monkeys and a deer."),
    "santos": ("Alberto Santos-Dumont moved from Brazil to Paris and flew his own airships over the city. In 1906 he flew his airplane, the 14-bis, in front of crowds.",
               "He is said to have asked a jeweler for one of the first wristwatches so he could check the time while flying."),
    "hillary": ("Edmund Hillary was a beekeeper from New Zealand. On 29 May 1953 he and the Sherpa climber Tenzing Norgay became the first people known to stand on top of Mount Everest.",
                "Afterward he helped build schools and clinics in Nepal."),
    "rozman": ("Levy Rozman is a chess International Master from New York who makes chess videos. His Gotham Chess channel is watched by millions of people.",
               "He explains famous games in plain, friendly language."),
    "nakamura": ("Hikaru Nakamura was born in Japan and grew up in the United States. He became a grandmaster at 15 and is one of the best speed-chess players in history.",
                 "He is also a popular chess streamer."),
    "ding": ("Ding Liren became the 17th world champion in 2023. Earlier he went 100 games in a row without losing a classical game.",
             "He is known as a calm, polite player."),
    "kasparov": ("Garry Kasparov became world champion at 22 in 1985. In 1997 he played a famous match against the computer Deep Blue, which won.",
                 "He was ranked number one in the world for almost 20 years."),
    "carlsen": ("Magnus Carlsen became a grandmaster at 13 and world champion in 2013. He kept the title for ten years.",
                "In 2014 he reached the highest rating in chess history up to then, 2882."),
    "morphy": ("Paul Morphy was a lawyer's son from New Orleans. In 1858 he traveled to Europe and beat the best players there, then stopped playing in public. Many people call him the unofficial world champion.",
               "He could play whole games without looking at a board."),
    "euwe": ("Max Euwe was a math teacher from Amsterdam. In 1935 he beat Alexander Alekhine in a long match to become world champion.",
             "Later he led FIDE, the world chess federation."),
    "polgar": ("Judit Polgár learned chess with her two sisters in Budapest. She became a grandmaster at 15 in 1991 and is the strongest woman player in history.",
               "She beat Garry Kasparov in a rapid game in 2002."),
    "lasker": ("Emanuel Lasker was world champion from 1894 to 1921, 27 years, the longest reign ever. He was also a mathematician.",
               "He was friends with Albert Einstein."),
    "alekhine": ("Alexander Alekhine was born in Moscow. He won the world title in 1927 by beating Capablanca, and he was famous for blindfold chess, playing without seeing the board.",
                 "That title match took 34 games."),
    "einstein": ("Albert Einstein was born in Ulm in 1879. His ideas about space, time and gravity changed physics, and he won the Nobel Prize in 1921.",
                 "He played the violin."),
    "gandhi": ("Mahatma Gandhi led India's movement for independence, using peaceful marches instead of fighting.",
               "In 1930 he walked about 240 miles in the famous Salt March."),
    "mozart": ("Wolfgang Amadeus Mozart was born in Salzburg in 1756. As a child he played for kings and queens across Europe.",
               "He wrote more than 600 pieces of music."),
    "earhart": ("Amelia Earhart grew up in Atchison, Kansas. In 1932 she was the first woman to fly alone across the Atlantic Ocean.",
                "In 1935 she was the first person to fly alone from Hawaii to California."),
    "lovelace": ("Ada Lovelace was an English mathematician. In 1843 she wrote notes for Charles Babbage's Analytical Engine, including a set of steps for it to follow. Many people call these the first computer program.",
                 "Her father was the poet Lord Byron."),
    "giza": ("The Great Pyramid of Giza was built about 4,500 years ago for the pharaoh Khufu. For almost 4,000 years it was the tallest building people had made.",
             "It is made of more than two million stone blocks."),
    "tajmahal": ("The Taj Mahal in Agra was built by Emperor Shah Jahan in memory of his wife, Mumtaz Mahal. It was finished around 1653.",
                 "Its white marble looks pink, gold or blue at different times of day."),
    "machupicchu": ("Machu Picchu is a city built by the Inca around 1450, high in the Andes. It became world famous after explorer Hiram Bingham visited in 1911.",
                    "It sits about 2,400 meters above sea level."),
    "greatwall": ("The Great Wall of China is a chain of walls and towers built over many centuries to protect northern China. Badaling, near Beijing, is one of the best-known parts.",
                  "All its sections together are longer than 20,000 kilometers."),
    "sydney": ("The Sydney Opera House opened in 1973 on the harbor in Sydney. Its white roof looks like sails or seashells.",
               "The roof is covered with more than a million tiles."),
    "eiffel": ("The Eiffel Tower was built for a world's fair and finished in 1889. At about 330 meters tall, it was the tallest structure in the world until 1930.",
               "It is repainted by hand about every seven years."),
    "colosseum": ("The Colosseum in Rome opened in the year 80. It could hold around 50,000 people watching shows and contests.",
                  "Dozens of entrances helped crowds find their seats quickly."),
    "christ": ("Christ the Redeemer stands on Corcovado mountain above Rio de Janeiro. It was finished in 1931 and is about 30 meters tall.",
               "Its outstretched arms are about 28 meters wide."),
}
assert set(ABOUT) == {m["key"] for m in MASTERS}
for _mm in MASTERS:
    _mm["about"], _mm["fun"] = ABOUT[_mm["key"]]

# Each master's single prize, cycled so the tour is not 38 of the same thing: a themed Pokémon most of the
# time, sometimes a pack of partner food, a rare Pokémon, or two themed Pokémon.
# Some stops stay hidden until the player's Puzzle Battle rating reaches a tier, so the map opens up step by
# step. The best rating ever reached counts (see _best_rating), so a stop never hides again. The tiers rise by 100.
RATING_TIERS = {
    1900: ["morphy", "euwe", "polgar", "lasker", "alekhine"],
    2000: ["einstein", "gandhi", "mozart", "earhart", "lovelace"],
    2100: ["giza", "tajmahal", "machupicchu", "greatwall", "sydney", "eiffel", "colosseum", "christ"],
}
_PRIZES = ["catch", "foods", "catch", "rare", "catch", "double"]
for _i, _mm in enumerate(MASTERS):
    _mm["prize"] = _PRIZES[_i % len(_PRIZES)]
for _need, _keys in RATING_TIERS.items():
    for _k in _keys:
        _next = next(m for m in MASTERS if m["key"] == _k)
        assert _next["hidden"] is None, _k
        _next["hidden"] = {"kind": "rating", "n": _need, "hint": f"Reach a Puzzle Battle rating of {_need}."}
del _mm


_BY_KEY = {m["key"]: m for m in MASTERS}
_AVATAR = "/static/masters/{}.png"


class TourError(ValueError):
    """A request that can't be carried out. Safe to show a kid."""


def _now(now):
    return now or datetime.now(timezone.utc).strftime(_FMT)


_HINTS = {"filter": "These puzzles come from Puzzle Battles. Pick the matching filters on the battle page.",
          "import": "Import new games from Chess.com or a PGN after you accept this. Games you imported before do not count.",
          "homework": "When the week's homework is done, tap the button. A parent checks it and confirms with the PIN.",
          "report": "Do it, then tap the button. A parent checks it and confirms with the PIN."}


def request_key(master_key, idx):
    return f"{master_key}:{idx}"


def _resolve(req, uname):
    """The request this player actually sees: a real-world request meant for other players shows its alt."""
    only = req.get("only")
    if only and (uname or "").lower() not in only:
        return req["alt"]
    return req


def _uname(conn, user_id):
    row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    return row[0] if row else ""


def _lookup(rkey, uname=None):
    mk, _, i = (rkey or "").partition(":")
    m = _BY_KEY.get(mk)
    if not m or not i.isdigit() or int(i) >= len(m["requests"]):
        raise TourError("There is no such request.")
    return m, int(i), _resolve(m["requests"][int(i)], uname)


_SOURCE_WORDS = {"master": "from master games", "masterVsMaster": "from master vs master games",
                 "superGM": "from super grandmaster games"}


def _filter_label(n, f):
    s = "" if n == 1 else "s"
    labels = {k: dict(c) for k, c in puzzle_filters._CHOICES.items()}
    adj = []
    if "goal" in f:
        adj.append(labels["goal"][f["goal"]].split(":")[0].lower())
    if "core" in f:
        adj.append(core_tactics.LABELS[f["core"]].lower())
    for key in ("phase", "endgame"):
        if key in f:
            adj.append(labels[key][f[key]].lower())
    if "opening" in f:
        adj.append(labels["opening"][f["opening"]])
    text = f"Solve {n} {' '.join(adj)} puzzle{s}".replace("  ", " ")
    if "source" in f:
        text += " " + _SOURCE_WORDS[f["source"]]
    if f.get("min_elo"):
        text += f" rated {f['min_elo']}+"
    return text


_SUBJECTS = {"math": "math", "french": "French"}


def label(req):
    n, kind = req["n"], req["kind"]
    s = "" if n == 1 else "s"
    if kind == "filter":
        return _filter_label(n, req["filter"])
    if kind == "fast":
        return f"Solve {n} puzzle{s} on the first try in under {req['secs']} seconds each"
    if kind == "streak":
        return f"Solve {n} puzzles in a row without an error"
    if kind == "import":
        return f"Import {n} new game{s}"
    if kind == "report":
        return REPORTS[req["what"]]
    if kind == "homework":
        if n == 1:
            return f"Finish this week's {_SUBJECTS[req['subject']]} homework"
        return f"Finish your {_SUBJECTS[req['subject']]} homework for {n} weeks"
    if kind == "puzzles":
        return f"Solve {n} puzzle{s}"
    if kind == "firsttry":
        return f"Solve {n} puzzle{s} on the first try"
    if kind == "tactic":
        return f"Solve {n} {core_tactics.LABELS[req['tactic']].lower()} puzzle{s}"
    if kind == "days":
        return f"Train on {n} different days"
    if kind == "deep":
        return f"Solve {n} puzzle{s} on the first try after thinking 10 seconds or more"
    if kind == "mix":
        return f"Solve puzzles with {n} different kinds of tactics"
    if kind == "battles":
        return f"Win {n} Puzzle Battle{s}"
    return f"Win {n} Puzzle Battle{s} without losing any HP"


# ---- counting (derived from rows the training features already write) ----

def _solved_puzzles(conn, user_id, since, first_try=False, deep=False, flt=None, max_ms=None):
    """(puzzle_id, tactics) for puzzles solved correctly without a hint at or after `since` that the
    player had not already solved before `since`. `flt` keeps only Lichess puzzles matching a battle-page
    filter; `max_ms` keeps only quick solves."""
    join, extra, args = "", "", [user_id, since]
    if flt:
        join = "JOIN lichess_puzzles ON lichess_puzzles.id = p.lichess_id"
        extra, fargs = puzzle_filters.where(flt)
        args += fargs
    if first_try:
        extra += " AND a.attempt_no = 1"
    if deep:
        extra += " AND a.deep_think = 1"
    if max_ms:
        extra += " AND a.think_ms < ?"
        args.append(max_ms)
    return conn.execute(
        f"""SELECT a.puzzle_id, p.tactics FROM puzzle_attempts a JOIN puzzles p ON p.id = a.puzzle_id {join}
            WHERE a.user_id = ? AND a.correct = 1 AND a.hinted = 0 AND a.created_at >= ? {extra}
              AND NOT EXISTS (SELECT 1 FROM puzzle_attempts b WHERE b.user_id = a.user_id
                              AND b.puzzle_id = a.puzzle_id AND b.correct = 1 AND b.created_at < ?)
            GROUP BY a.puzzle_id""", (*args, since)).fetchall()


def _battles_won(conn, user_id, since):
    return conn.execute("SELECT state FROM battles WHERE user_id = ? AND status = 'won' AND ended_at >= ?",
                        (user_id, since)).fetchall()


def _is_flawless(state_json):
    try:
        me = json.loads(state_json or "{}").get("me") or {}
        return bool(me) and me["cur_hp"] >= me["hp"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def count(conn, user_id, req, since, rkey=None):
    kind = req["kind"]
    if kind in ("homework", "report"):
        return conn.execute("SELECT COUNT(*) FROM tour_homework WHERE user_id = ? AND request_key = ? "
                            "AND confirmed_at IS NOT NULL AND claimed_at >= ?", (user_id, rkey, since)).fetchone()[0]
    if kind == "puzzles":
        return len(_solved_puzzles(conn, user_id, since))
    if kind == "firsttry":
        return len(_solved_puzzles(conn, user_id, since, first_try=True))
    if kind == "tactic":
        return sum(1 for r in _solved_puzzles(conn, user_id, since) if req["tactic"] in core_tactics.of_puzzle(r["tactics"]))
    if kind == "filter":
        return len(_solved_puzzles(conn, user_id, since, flt=req["filter"]))
    if kind == "fast":
        return len(_solved_puzzles(conn, user_id, since, first_try=True, max_ms=req["secs"] * 1000))
    if kind == "streak":
        best = run = 0     # the best run since accepting, so a mistake never takes progress away
        for r in conn.execute("SELECT correct, hinted, attempt_no FROM puzzle_attempts WHERE user_id = ? "
                              "AND created_at >= ? ORDER BY created_at, id", (user_id, since)):
            run = run + 1 if (r["correct"] and not r["hinted"] and r["attempt_no"] == 1) else 0
            best = max(best, run)
        return best
    if kind == "import":
        return conn.execute("SELECT COUNT(*) FROM games WHERE user_id = ? AND created_at >= ?",
                            (user_id, since)).fetchone()[0]
    if kind == "deep":
        return len(_solved_puzzles(conn, user_id, since, first_try=True, deep=True))
    if kind == "mix":
        return len({k for r in _solved_puzzles(conn, user_id, since) for k in core_tactics.of_puzzle(r["tactics"])})
    if kind == "days":
        return conn.execute("SELECT COUNT(DISTINCT date(created_at)) FROM puzzle_attempts WHERE user_id = ? AND correct = 1 "
                            "AND hinted = 0 AND created_at >= ?", (user_id, since)).fetchone()[0]
    rows = _battles_won(conn, user_id, since)
    if kind == "battles":
        return len(rows)
    return sum(1 for r in rows if _is_flawless(r["state"]))


# ---- hidden masters ----

def _seal_keys(conn, user_id):
    return {r[0] for r in conn.execute("SELECT stop_key FROM tour_stamps WHERE user_id = ?", (user_id,))}


def _best_rating(conn, user_id):
    """The highest Puzzle Battle rating the player has had, so an unlocked stop never hides again."""
    cur = conn.execute("SELECT rating FROM player_ratings WHERE user_id = ?", (user_id,)).fetchone()
    top = conn.execute("SELECT MAX(rating_after) FROM rating_history WHERE user_id = ?", (user_id,)).fetchone()[0]
    return round(max(cur[0] if cur else 0, top or 0))


def _unlock_progress(conn, user_id, rule, started, seals):
    """(have, need) toward a hidden master's unlock."""
    kind, need = rule["kind"], rule["n"]
    if kind == "rating":
        return min(need, _best_rating(conn, user_id)), need
    if kind == "seals":
        return len(seals), need
    if kind == "flawless":
        return min(need, sum(1 for r in _battles_won(conn, user_id, started) if _is_flawless(r["state"]))), need
    if kind == "deep":
        have = conn.execute("SELECT COUNT(*) FROM puzzle_attempts WHERE user_id = ? AND deep_think = 1 AND created_at >= ?",
                            (user_id, started)).fetchone()[0]
        return min(need, have), need
    legend = conn.execute(f"SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ? AND caught_at >= ? "
                          f"AND pokemon_id IN ({','.join(str(i) for i in sorted(LEGENDARY))})",
                          (user_id, started)).fetchone()[0] > 0
    have = sum(1 for k in rule["needs"] if k in seals) + (1 if legend else 0)
    return have, need


def is_unlocked(conn, user_id, master, started, seals):
    if not master["hidden"]:
        return True
    have, need = _unlock_progress(conn, user_id, master["hidden"], started, seals)
    return have >= need


# ---- rewards ----

def _pokemon(pid):
    return {"id": pid, "name": NAMES[pid - 1], "image": sprite(pid), "animated": f"/static/pokedex/anim/{pid}.gif"}


def _reward_spec(master, idx, req=None):
    """The first request pays nothing; the last pays the master's one prize ($1 for a real-world request)."""
    if idx < len(master["requests"]) - 1:
        return {"type": "none"}
    if req and req.get("prize") == "cash":
        return {"type": "cash", "cents": CASH_CENTS}
    kind = master["prize"]
    if kind == "foods":
        tactic, _ = master["food"]
        return {"type": "foods", "items": [[tactic, "medium"], ["general", "small"], ["general", "small"]]}
    return {"type": kind, "pool": master["pool"]}


def _owned(conn, user_id):
    return {r[0] for r in conn.execute("SELECT pokemon_id FROM pokedex_catches WHERE user_id = ?", (user_id,))}


def _catch_one(conn, user_id, pool, rng, avoid=()):
    owned = _owned(conn, user_id) | set(avoid)
    fresh = [p for p in pool if p not in owned]
    pid = rng.choice(fresh or [p for p in pool if p not in avoid] or pool)
    conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                 (user_id, pid, user_id))
    return pid, pid in fresh


def _grant(conn, user_id, spec, rng, pool=None):
    kind = spec["type"]
    if kind in ("catch", "rare", "double"):
        from badges import check_badges     # a new catch can complete a Pokédex badge
        if kind == "rare":
            pid, new = _catch_one(conn, user_id, sorted(RARE), rng)
            out = {"type": "catch", "pokemon": _pokemon(pid), "new": new, "rare": True}
        elif kind == "double":
            a, na = _catch_one(conn, user_id, pool or spec["pool"], rng)
            b, nb = _catch_one(conn, user_id, pool or spec["pool"], rng, avoid=(a,))
            out = {"type": "catches", "pokemon": [_pokemon(a), _pokemon(b)], "new": [na, nb]}
        else:
            pid, new = _catch_one(conn, user_id, spec["pool"], rng)
            out = {"type": "catch", "pokemon": _pokemon(pid), "new": new}
        check_badges(conn, user_id)
        return out
    if kind == "foods":
        foods = [partner.grant_food(conn, user_id, None, t, sz) for t, sz in spec["items"]]
        return {"type": "foods", "foods": foods, "label": f"{len(foods)} partner foods"}
    if kind == "cash":
        return {"type": "cash", "cents": spec["cents"], "label": f"${spec['cents'] / 100:.0f}"}
    return {"type": "none"}


_PREVIEW = {"none": "Counts toward the seal", "foods": "A pack of partner foods", "catch": "A Pokémon encounter",
            "rare": "A rare Pokémon", "double": "Two Pokémon", "cash": "$1, paid by a parent"}


def _preview(spec):
    return _PREVIEW[spec["type"]]


# ---- state machine ----

def ensure_started(conn, user_id, now):
    conn.execute("INSERT OR IGNORE INTO tour_player (user_id, started_at) VALUES (?, ?)", (user_id, now))
    return conn.execute("SELECT started_at FROM tour_player WHERE user_id = ?", (user_id,)).fetchone()[0]


def _rows(conn, user_id):
    return {r["request_key"]: r for r in conn.execute("SELECT * FROM tour_requests WHERE user_id = ?", (user_id,))}


def _settle(conn, user_id, now, rng, started):
    """Complete due requests, then award seals. Returns what happened, for the caller's toast."""
    done = []
    uname = _uname(conn, user_id)
    for rkey, row in _rows(conn, user_id).items():
        if row["completed_at"]:
            continue
        m, idx, req = _lookup(rkey, uname)
        if count(conn, user_id, req, row["accepted_at"], rkey) < req["n"]:
            continue
        cur = conn.execute("UPDATE tour_requests SET completed_at = ?, reward = '{}' "
                           "WHERE user_id = ? AND request_key = ? AND completed_at IS NULL", (now, user_id, rkey))
        if cur.rowcount:    # the latch: only the call that flips completed_at pays
            reward = _grant(conn, user_id, _reward_spec(m, idx, req), rng, m["pool"])
            if reward["type"] == "cash":     # a parent pays it and marks it paid (the unique key pays it once)
                conn.execute("INSERT OR IGNORE INTO tour_cash (user_id, request_key, cents, earned_at) VALUES (?, ?, ?, ?)",
                             (user_id, rkey, reward["cents"], now))
            conn.execute("UPDATE tour_requests SET reward = ? WHERE user_id = ? AND request_key = ?",
                         (json.dumps(reward), user_id, rkey))
            done.append(rkey)
    finished = {r["request_key"] for r in conn.execute(
        "SELECT request_key FROM tour_requests WHERE user_id = ? AND completed_at IS NOT NULL", (user_id,))}
    sealed = []
    for m in MASTERS:
        if all(request_key(m["key"], i) in finished for i in range(len(m["requests"]))):
            cur = conn.execute("INSERT OR IGNORE INTO tour_stamps (user_id, stop_key, earned_at, reward) VALUES (?, ?, ?, ?)",
                               (user_id, m["key"], now, '{"type": "stamp"}'))
            if cur.rowcount:
                sealed.append(m["key"])
    return done, sealed


def accept(conn, user_id, rkey, now=None):
    now = _now(now)
    started = ensure_started(conn, user_id, now)
    m, idx, req = _lookup(rkey)
    seals = _seal_keys(conn, user_id)
    if not is_unlocked(conn, user_id, m, started, seals):
        raise TourError("You have not met this master yet.")
    _settle(conn, user_id, now, random, started)       # a request that training already finished must not hold a slot
    rows = _rows(conn, user_id)
    if rkey in rows:
        raise TourError("You already have this request." if not rows[rkey]["completed_at"] else "You already finished this request.")
    if sum(1 for r in rows.values() if not r["completed_at"]) >= MAX_ACTIVE:
        raise TourError(f"You can have {MAX_ACTIVE} requests at a time. Finish or drop one first.")
    # The limit is checked again inside the INSERT, one statement, so two taps at once cannot both pass the check above.
    try:
        cur = conn.execute("INSERT INTO tour_requests (user_id, request_key, accepted_at) "
                           "SELECT ?, ?, ? WHERE (SELECT COUNT(*) FROM tour_requests WHERE user_id = ? AND completed_at IS NULL) < ?",
                           (user_id, rkey, now, user_id, MAX_ACTIVE))
    except sqlite3.IntegrityError:        # the same request was accepted a moment ago
        raise TourError("You already have this request.")
    if not cur.rowcount:
        raise TourError(f"You can have {MAX_ACTIVE} requests at a time. Finish or drop one first.")
    return state(conn, user_id, now)


def abandon(conn, user_id, rkey, now=None):
    now = _now(now)
    _lookup(rkey)
    row = conn.execute("SELECT completed_at FROM tour_requests WHERE user_id = ? AND request_key = ?",
                       (user_id, rkey)).fetchone()
    if not row:
        raise TourError("You do not have this request.")
    if row["completed_at"]:
        raise TourError("That request is already finished.")
    conn.execute("DELETE FROM tour_requests WHERE user_id = ? AND request_key = ? AND completed_at IS NULL", (user_id, rkey))
    conn.execute("DELETE FROM tour_homework WHERE user_id = ? AND request_key = ?", (user_id, rkey))
    return state(conn, user_id, now)


def _week(today=None):
    """The family's local ISO week, such as 2026-W50. Homework is reported once a week."""
    y, w, _ = (today or local_today()).isocalendar()
    return f"{y}-W{w:02d}"


def _claim_day(req, today=None):
    """Homework is reported once a week. A real-world report is reported once."""
    return "once" if req["kind"] == "report" else _week(today)


def claim_homework(conn, user_id, rkey, now=None, today=None):
    """The player says they did homework or a real-world request. Nothing counts until a parent confirms it."""
    now = _now(now)
    _, _, req = _lookup(rkey, _uname(conn, user_id))
    row = _rows(conn, user_id).get(rkey)
    if req["kind"] not in ("homework", "report") or not row or row["completed_at"]:
        raise TourError("There is nothing to report for this request.")
    day = _claim_day(req, today)
    if conn.execute("SELECT 1 FROM tour_homework WHERE user_id = ? AND request_key = ? AND day = ? AND declined_at IS NULL",
                    (user_id, rkey, day)).fetchone():
        raise TourError("You already told a parent about this." if day == "once"
                        else "You already told a parent about this week's homework. Come back next week.")
    conn.execute("INSERT INTO tour_homework (user_id, request_key, day, claimed_at) VALUES (?, ?, ?, ?)", (user_id, rkey, day, now))
    return state(conn, user_id, now)


def resolve_cash(conn, user_id, cash_id, now=None):
    """A parent says they paid a $1 prize (the caller checked the PIN)."""
    now = _now(now)
    cur = conn.execute("UPDATE tour_cash SET paid_at = ? WHERE id = ? AND user_id = ? AND paid_at IS NULL", (now, cash_id, user_id))
    if not cur.rowcount:
        raise TourError("That prize is not waiting to be paid.")
    return state(conn, user_id, now)


def resolve_homework(conn, user_id, claim_id, action, now=None):
    """A parent confirms or declines a homework claim (the caller checked the PIN)."""
    now = _now(now)
    if action not in ("confirm", "decline"):
        raise TourError("Unknown action.")
    col = "confirmed_at" if action == "confirm" else "declined_at"
    cur = conn.execute(f"UPDATE tour_homework SET {col} = ? WHERE id = ? AND user_id = ? "
                       "AND confirmed_at IS NULL AND declined_at IS NULL", (now, claim_id, user_id))
    if not cur.rowcount:
        raise TourError("That homework is not waiting for a parent.")
    return state(conn, user_id, now)


def mark_seen(conn, user_id, now=None):
    conn.execute("UPDATE tour_requests SET seen = 1 WHERE user_id = ? AND completed_at IS NOT NULL", (user_id,))
    return state(conn, user_id, now)


def state(conn, user_id, now=None, rng=random):
    """The tour for the page. Opening it starts the tour and settles whatever is due. The caller commits."""
    now = _now(now)
    started = ensure_started(conn, user_id, now)
    done, sealed = _settle(conn, user_id, now, rng, started)
    rows = _rows(conn, user_id)
    uname = _uname(conn, user_id)
    seals = {r["stop_key"]: r for r in conn.execute("SELECT * FROM tour_stamps WHERE user_id = ?", (user_id,))}
    masters = []
    for i, m in enumerate(MASTERS):
        base = {"lat": m["lat"], "lon": m["lon"], "hidden": bool(m["hidden"])}
        if not is_unlocked(conn, user_id, m, started, set(seals)):
            have, need = _unlock_progress(conn, user_id, m["hidden"], started, set(seals))
            masters.append(dict(base, key=f"secret{i}", name="???", status="locked", place="A hidden master",
                                hint=m["hidden"]["hint"], have=have, need=need))
            continue
        reqs = []
        for j, req in enumerate(m["requests"]):
            req = _resolve(req, uname)
            rk, row = request_key(m["key"], j), rows.get(request_key(m["key"], j))
            spec = _reward_spec(m, j, req)
            d = {"key": rk, "label": label(req), "need": req["n"], "kind": req["kind"], "preview": _preview(spec), "hint": _HINTS.get(req["kind"])}
            if not row:
                d.update(state="available", have=0)
            elif row["completed_at"]:
                d.update(state="done", have=req["n"], reward=json.loads(row["reward"] or "{}"), unseen=not row["seen"])
            else:
                d.update(state="active", have=min(req["n"], count(conn, user_id, req, row["accepted_at"], rk)))
                if req["kind"] in ("homework", "report"):
                    hw = conn.execute("SELECT day, confirmed_at, declined_at FROM tour_homework WHERE user_id = ? AND request_key = ? "
                                      "AND declined_at IS NULL ORDER BY id DESC LIMIT 1", (user_id, rk)).fetchone()
                    d.update(waiting=bool(hw and not hw["confirmed_at"]),
                             can_claim=not (hw and hw["day"] == _claim_day(req)))
            reqs.append(d)
        masters.append(dict(base, key=m["key"], name=m["name"], field=m["field"], place=m["place"], fact=m["fact"],
                            about=m["about"], fun=m["fun"], say=m["say"], avatar=_AVATAR.format(m["key"]), requests=reqs,
                            status="sealed" if m["key"] in seals else "open",
                            sealed_at=seals[m["key"]]["earned_at"] if m["key"] in seals else None))
    active = sum(1 for r in rows.values() if not r["completed_at"])
    waiting = []
    for r in conn.execute("SELECT id, request_key, claimed_at FROM tour_homework WHERE user_id = ? AND confirmed_at IS NULL "
                          "AND declined_at IS NULL ORDER BY id", (user_id,)):
        m, _, req = _lookup(r["request_key"], uname)
        text = label(req) if req["kind"] == "report" else f"{_SUBJECTS[req['subject']]} homework"
        waiting.append({"id": r["id"], "master": m["name"], "subject": req.get("subject") and _SUBJECTS[req["subject"]],
                        "text": text, "claimed_at": r["claimed_at"]})
    cash = [{"id": r["id"], "master": _lookup(r["request_key"])[0]["name"], "cents": r["cents"], "earned_at": r["earned_at"]}
            for r in conn.execute("SELECT id, request_key, cents, earned_at FROM tour_cash WHERE user_id = ? AND paid_at IS NULL ORDER BY id", (user_id,))]
    p = partner.get_partner(conn, user_id)
    mate = None if not p else {"id": p["id"], "name": p["name"], "level": p["level"], "image": p["image"],
                               "animated": f"/static/pokedex/anim/{p['id']}.gif"}
    return {"masters": masters, "homework_waiting": waiting, "cash_owed": cash, "partner": mate, "active": active, "max_active": MAX_ACTIVE, "seals": len(seals),
            "total": len(MASTERS), "completed_now": done, "sealed_now": sealed,
            "unseen": any(rq.get("unseen") for mm in masters for rq in mm.get("requests", []))}
