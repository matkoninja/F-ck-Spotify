import os
import csv
from spotipy.oauth2 import SpotifyOAuth
import spotipy
from googleapiclient.discovery import build
from dotenv import load_dotenv
from time import sleep
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from time import sleep
import requests
from bs4 import BeautifulSoup
import urllib.parse
import json
import os
from dataclasses import dataclass
from typing import Set, Tuple

@dataclass(frozen=True)
class Song:
    name: str
    interpret: str

    def as_tuple(self) -> Tuple[str, str]:
        return (self.name, self.interpret)

    def __str__(self):
        return f"{self.name} - {self.interpret}"
    
SEEN_FILE = "seen_tracks.json"
PLAYLIST_FILTER = [
    "Your",
    "Playlists",
    "HERE"
]
# Spotify credentials
SPOTIFY_CLIENT_ID = "CLIENT ID HERE"
SPOTIFY_CLIENT_SECRET = "SECRET HERE"
SPOTIFY_REDIRECT_URI = "http://127.0.0.1:8080/callback"

# YouTube credentials
YOUTUBE_KEYS = [
    "Youtube",
    "Links",
    "HERE"
]

# Initialize Spotify and YouTube clients
sp = spotipy.Spotify(auth_manager=SpotifyOAuth(
    client_id=SPOTIFY_CLIENT_ID,
    client_secret=SPOTIFY_CLIENT_SECRET,
    redirect_uri=SPOTIFY_REDIRECT_URI,
    scope="playlist-read-private playlist-read-collaborative"
))

key_index = 0
youtube = build("youtube", "v3", developerKey=YOUTUBE_KEYS[key_index])

def rotate_key():
    """Rotate to the next YouTube API key"""
    global key_index, youtube
    key_index += 1
    if key_index < len(YOUTUBE_KEYS):
        print(f"🔑 Switching to API key #{key_index + 1}")
        youtube = build("youtube", "v3", developerKey=YOUTUBE_KEYS[key_index])
    else:
        print("⚠️ No more API keys left!")

def get_all_playlists(limit=20):
    """Fetch user's playlists (default = 20)"""
    playlists = []
    results = sp.current_user_playlists(limit=limit)
    while results:
        playlists.extend(results['items'])
        if results['next']:
            results = sp.next(results)
        else:
            break
    return playlists


def get_playlist_tracks(playlist_id):
    """Fetch all track names + artists from a given playlist"""
    results = sp.playlist_items(playlist_id, additional_types=["track"])
    tracks = []
    while results:
        for item in results['items']:
            track = item['track']
            if track:
                name = track['name']
                artist = track['artists'][0]['name']
                tracks.append((name, artist))
        if results['next']:
            results = sp.next(results)
        else:
            break
    return tracks

def search_youtube_fallback(query):
    query = urllib.parse.quote(query)
    url = f"https://www.youtube.com/results?search_query={query}"
    html = requests.get(url).text
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.select("a"):
        href = link.get("href", "")
        if "/watch?v=" in href:
            return f"https://www.youtube.com{href}"
    return None

def search_youtube(query):
    """Search YouTube for a song and return first matching URL"""
    global youtube  # ensure we use the global instance

    try:
        req = youtube.search().list(
            q=query,
            part="snippet",
            type="video",
            maxResults=1
        )
        res = req.execute()

        if res["items"]:
            video_id = res["items"][0]["id"]["videoId"]
            return f"https://www.youtube.com/watch?v={video_id}"

    except HttpError as e:
            if "quotaExceeded" in str(e):
                print("⚠️ Quota exceeded, switching key...")
                rotate_key()
                sleep(1)
                if key_index > len(YOUTUBE_KEYS)-1:
                    print("⚠️ All API keys are exhausted")
                    return
                return search_youtube(query)
            else:
                print(f"⚠️ YouTube API error on '{query}': {e}")
                print("⚠️ All API keys might be exhausted. Falling back to web search...")
                return search_youtube_fallback(query)
    except Exception as e:
        print(f"⚠️ General error on '{query}': {e}")
        print("⚠️ Falling back to web search...")
        return search_youtube_fallback(query)

    return None



def load_seen_tracks() -> Set[Song]:
    """Load already processed songs from disk"""
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Convert [["Song", "Artist"], ...] → set of Song objects
            return {Song(name=item[0], interpret=item[1]) for item in data if len(item) == 2}
    return set()

def save_seen_tracks(seen_tracks: Set[Song]):
    """Save processed songs to disk"""
    data = [[song.name, song.interpret] for song in seen_tracks]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def main():
    print("🎧 Fetching your Spotify playlists...")
    playlists = get_all_playlists(limit=20)
    print(f"Found {len(playlists)} playlists.\n")

    seen_tracks = load_seen_tracks()
    all_results = []

    for p in playlists:
        playlist_name = p["name"]

        # 🎯 Filter check
        if PLAYLIST_FILTER and playlist_name not in PLAYLIST_FILTER:
            print(f"🚫 Skipping playlist: {playlist_name}")
            continue
        print(f"📀 Processing playlist: {playlist_name}")
        tracks = get_playlist_tracks(p["id"])
        print(f"  → {len(tracks)} tracks found")

        for track in tracks:
            if key_index >= len(YOUTUBE_KEYS)-1:
                print("⚠️ All API keys are exhausted. Falling back to web search...")
                break

            name, interpret = track
            
            song = Song(name.strip(), interpret.strip())
            
            if song in seen_tracks:
                print(f"    ⏭️ Skipping duplicate: {track}")
                continue

            yt_link = search_youtube(str(song).replace("-", ""))
            seen_tracks.add(song)

            if yt_link:
                print(f"    🎵 {song} → {yt_link}")
            else:
                print(f"    ⚠️ No result for: {song}")

            all_results.append({
                "Playlist": playlist_name,
                "Track": song,
                "YouTube URL": yt_link
            })

            # Save progress every few songs
            if len(seen_tracks) % 10 == 0:
                save_seen_tracks(seen_tracks)
                print("💾 Progress saved.")

            sleep(0.2)

    # Save final results and seen tracks
    save_seen_tracks(seen_tracks)
    with open("spotify_youtube_all.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["Playlist", "Track", "YouTube URL"])
        writer.writeheader()
        writer.writerows(all_results)

    print("\n✅ All done! Links saved to spotify_youtube_all.csv")


if __name__ == "__main__":
    main()


