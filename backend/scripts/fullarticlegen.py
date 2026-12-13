#!/usr/bin/env python3
"""
Automated SEO Blog Article Generator for overcomerpoolcue.com

Generates 1500+ word SEO-optimized pool articles with Ollama Cloud (see
llm.py), runs each one through the auto-moderator (see moderator.py), and
publishes only approved articles. It then fetches a matching Unsplash image
and assigns a realistic fake human author.

Topics rotate across categories: each run picks the category that has gone
longest without an article, then a topic in it that has not been written yet.
When a category's list is used up, the LLM suggests a fresh topic that does
not repeat any existing title.

Usage:
    python scripts/fullarticlegen.py --dry-run   # Generate + moderate, print, write nothing
    python scripts/fullarticlegen.py --test      # Publish one article and exit
    python scripts/fullarticlegen.py             # Keep at least one article per ARTICLE_INTERVAL_HOURS
"""

import asyncio
import argparse
import difflib
import os
import random
import re
import secrets
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv
from sqlalchemy import func, select

# ── load .env ────────────────────────────────────────────────────────────────
load_dotenv(Path(__file__).parent.parent.parent / ".env")

# ── path so we can import backend modules ────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent.parent))
import llm  # noqa: E402
import moderator  # noqa: E402
from db import async_session_maker, init_db  # noqa: E402
from models import BlogPost, User, Profile  # noqa: E402
from auth import get_password_hash  # noqa: E402

# ── env vars ─────────────────────────────────────────────────────────────────
UNSPLASH_ACCESS_KEY  = os.getenv("UNSPLASH_ACCESS_KEY", "")
ARTICLE_BOT_USERNAME = os.getenv("ARTICLE_BOT_USERNAME", "article_bot")
# The bot account is inactive and never logs in; avoid a hard-coded default password.
ARTICLE_BOT_PASSWORD = os.getenv("ARTICLE_BOT_PASSWORD") or secrets.token_urlsafe(24)
SITE_URL             = os.getenv("SITE_DOMAIN", "https://overcomerpoolcue.com")

# ─────────────────────────────────────────────────────────────────────────────
# TOPIC LISTS
# ─────────────────────────────────────────────────────────────────────────────

POOL_TIPS_TOPICS = [
    # Fundamentals
    "How to Master the Perfect Pool Stance for Beginners",
    "Understanding Cue Ball Control: The Foundation of Great Pool",
    "How to Aim Better in Pool: Proven Techniques That Work",
    "The Correct Way to Hold a Pool Cue for Maximum Accuracy",
    "Ghost Ball Method Explained: Pocket Balls Every Time",
    "How to Use English (Side Spin) Effectively in Pool",
    "Top Spin vs Back Spin: When and How to Use Each",
    "How to Break Effectively in 8-Ball Pool",
    "How to Break in 9-Ball: Power, Aim, and Control",
    "Reading the Table: Strategic Thinking in Pool",
    "How to Play Safe: Defensive Pool Strategy Explained",
    "Cluster Busting Techniques Every Pool Player Needs",
    "How to Run Out in 8-Ball: Planning Your Shot Sequence",
    "Pattern Play in 9-Ball: Controlling the Cue Ball",
    "How to Master the Stop Shot in Pool",
    "Draw Shot Technique: Getting Maximum Backspin",
    "How to Execute a Perfect Stun Shot",
    "The Follow Shot: Using Top Spin to Your Advantage",
    "Masse Shot Tutorial for Intermediate Players",
    "Jump Shot Fundamentals: When and How to Use Them",
    "How to Practice Pool Alone and Improve Faster",
    "Drills to Improve Cue Ball Position Control",
    "Bank Shot Strategy: Angles, Speed, and Spin",
    "Combination Shots: When to Shoot Them and When to Avoid",
    "Carom Shots: Using Object Balls to Pocket Others",
    "How to Read Rails and Cushions Like a Pro",
    "Speed Control in Pool: The Most Underrated Skill",
    "Mental Game in Pool: Staying Focused Under Pressure",
    "Pre-Shot Routine: Why Consistency Beats Talent",
    "How to Identify and Fix Your Pool Stroke Problems",
    "Common Mistakes Beginners Make in Pool (And How to Fix Them)",
    "How to Practice Pool When You Only Have 30 Minutes",
    "The Art of the Safety in 10-Ball Pool",
    "How to Play One-Pocket: Strategy for Advanced Players",
    "Straight Pool (14.1): The Game That Built Champions",
    "How to Play 8-Ball by Official World Rules",
    "Three-Cushion Billiards: The Hardest Cue Sport Explained",
    "How to Win More Pool Matches Through Smart Shot Selection",
    "Pocket Speed: How Hard to Hit Shots in Pool",
    "Long Straight Shots: How to Sink Them Consistently",
    "Cut Shot Mastery: Pocketing Balls at Extreme Angles",
    "How to Handle Awkward Cue Ball Positions",
    "Playing from the Kitchen: Breaking Out of Tight Spots",
    "How to Use the Rails to Your Advantage",
    "The Half-Ball Hit: Your Most Reliable Reference Point",
    "Thin Cut Shots: Precision Technique for Advanced Players",
    "How to Practice the 9-Ball Pattern on Your Own",
    "Building a Solid Warm-Up Routine Before Pool Matches",
    "How to Develop Consistent Stroke Mechanics",
    "The Psychology of Pool: Winning the Mental Battle",
    "How to Handle Nerves During Tournament Pool",
    "Watching Professional Pool to Improve Your Game",
    "How to Film Your Pool Game and Analyze Your Mistakes",
    "Pool Table Maintenance Tips Every Player Should Know",
    "How to Choose a Pool Room and Find Good Competition",
    "Playing Pool Under Bar Rules vs Tournament Rules",
    "How to Hustle at Pool (The Legal Way)",
    "From Beginner to Intermediate: A Pool Player's Roadmap",
    "How to Achieve a Smooth Pendulum Stroke in Pool",
    "Kick Shots: Finding the Right Angle Every Time",
    "How to Play on Different Table Sizes (7ft, 8ft, 9ft)",
    "Rail Bridge vs Closed Bridge: Which Should You Use?",
    "Open Bridge Technique: The Foundation of Your Stroke",
    "Closed Bridge Mastery for Tight-Angle Shots",
    "Mechanical Bridge: Overcoming the Reach Problem",
    "How to Handle Frozen Balls in Pool",
    "Lagging for Break: How to Win the Toss",
    "8-Ball Solids vs Stripes Strategy: Smart Shot Selection",
    "How to Play Pool on a Fast Table vs a Slow Table",
    "New Cloth vs Old Cloth: Adjusting Your Game",
    "Chalk Properly: The Step Everyone Skips",
    "Ferrule and Tip Maintenance for Better Shots",
    "When to Replace Your Cue Tip: Signs and Tips",
    "How to Shape a Cue Tip for Maximum Control",
    "Hard Tip vs Soft Tip: Which Is Right for Your Game?",
    "Leather vs Phenolic Tips: A Complete Comparison",
    "How Cue Weight Affects Your Shooting Style",
    "How Cue Balance Point Affects Your Game",
    "Understanding Shaft Deflection in Pool Cues",
    "Low Deflection Shafts: Do They Really Help?",
    "Carbon Fiber Shafts: Are They Worth the Investment?",
    "How Grip Affects Your Pool Game",
    "Irish Linen Wrap vs Leather Wrap: A Comparison",
    "Stainless Steel Joints: Why They Matter",
    "How to Break In a New Pool Cue",
    "Cleaning and Maintaining Your Pool Cue",
    "How to Store a Pool Cue Properly",
    "Buying Your First Quality Pool Cue: What to Look For",
    "Two-Piece Cues vs One-Piece Cues for Serious Players",
    "Playing Snooker vs Pool: Key Differences",
    "How to Transition from Pool to Snooker",
    "Chinese 8-Ball: The World's Fastest Growing Cue Sport",
    "APA vs BCA Pool Leagues: Which Is Right for You?",
    "How to Sign Up for Local Pool Leagues and Tournaments",
    "Handicap Systems in Pool Leagues Explained",
    "How Professional Pool Players Practice",
    "Pool Tournaments: How to Prepare and What to Expect",
    "Double Elimination Brackets: Pool Tournament Format Explained",
    "Rack Technique: How to Rack a Tight, Legal 8-Ball Break",
    "How to Rack 9-Ball for a Perfect Diamond Rack",
    "The Magic Rack vs Traditional Rack: Pros and Cons",
    "How to Win at Billiards Bar Games",
    "Playing Pool for Money: Tips for Success",
    "Etiquette at the Pool Table: Unwritten Rules Every Player Knows",
    "How to Be a Good Pool Partner in Scotch Doubles",
]

CUE_TECHNIQUE_TOPICS = [
    "Bridge Hand Mastery: Building a Stable Platform for Every Shot",
    "How to Hold a Pool Cue Without Gripping Too Hard",
    "The Pendulum Stroke: Why It's the Secret to Consistent Pool",
    "Elbow Drop: The Key to a Straight Cue Stroke",
    "Follow-Through Technique: The Stroke Doesn't End at Contact",
    "Back Hand Grip Pressure: How Light Is Too Light?",
    "How to Align Your Body Correctly Before Every Shot",
    "Head Position During Your Pool Stroke: Where to Look",
    "Chin-on-Cue Technique: Pros and Cons",
    "How to Warm-Up Your Stroke Before Playing",
    "Common Grip Mistakes That Cause Inaccurate Shots",
    "Stroking Through the Cue Ball: What It Actually Means",
    "How to Stop Steering Your Pool Cue",
    "Bridge Length: How Far Should Your Bridge Be from the Cue Ball?",
    "Pause at the Back of the Stroke: Timing and Rhythm",
    "Backswing Length: How Far Back Should You Pull the Cue?",
    "Delivery Speed and Acceleration in the Pool Stroke",
    "How to Avoid Punching the Cue Ball",
    "Wrist Action in the Pool Stroke: Natural vs Rigid",
    "How to Hit Center Ball Every Time",
    "Top of Cue Ball vs Bottom: Hitting the Exact Spot",
    "The Feather Stroke: Practicing Touch Shots",
    "Shooting Around an Obstacle: Extended Bridge Techniques",
    "The Rail Bridge: Technique for Balls Close to the Cushion",
    "How to Shoot Over a Ball Without a Mechanical Bridge",
    "Elevated Cue Angle Shots: When and How",
    "How to Play a Controlled Masse Without Ripping the Cloth",
    "Understanding Tip Contact Point and Cue Ball Deflection",
    "English and Throw: Understanding Cue Ball-Object Ball Interaction",
    "Squirt and Deflection: How to Compensate Automatically",
    "Pivot Method for Low-Deflection Cues: A Step-by-Step Guide",
    "How to Develop a Consistent Pre-Shot Routine",
    "Practice Routines for a More Accurate Delivery",
    "The World 10-Ball Player's Stroke: What You Can Learn",
    "How to Copy the Stroke of Professional Pool Players",
    "Slow-Motion Analysis of a Perfect Pool Stroke",
    "How to Use a Tempo Stick to Improve Your Rhythm",
    "Dry Stroking: Why You Should Do It and How",
    "Playing in Rhythm: Tempo Drills for Pool",
    "How Breathing Affects Your Pool Stroke",
    "Relaxation Techniques for a Better Pool Stroke",
    "Shoulder Alignment: The Foundation Nobody Talks About",
    "Hip and Foot Stance for Lefties vs Righties",
    "How to Shoot Cross-Side Without Losing Accuracy",
    "The Closed Bridge for Extreme Shots",
    "Knuckle Bridge: An Alternative for Awkward Positions",
    "How to Shoot With Your Non-Dominant Hand",
    "Playing Off a Tight Rail: Body Mechanics",
    "Shooting Down the Length of the Table: Long Straight Shot Mechanics",
    "How to Stay Down on the Shot: Discipline and Practice",
]

SUCCESS_STORY_TOPICS = [
    "How I Improved My Pool Game in 90 Days With Daily Practice",
    "From Zero to League Champion: One Player's Journey",
    "How Playing Pool Changed My Discipline and Focus",
    "My First Pool Tournament: What I Learned Win or Lose",
    "How I Beat a Better Pool Player by Playing Smart",
    "The Day I Finally Understood Cue Ball Control",
    "How Pool Helped Me Build Confidence Off the Table",
    "From Bar Pool to Competitive Play: My Story",
    "How I Went From Breaking Racks to Running Racks",
    "The Practice Drill That Transformed My Game",
    "How I Learned to Control My Nerves at the Pool Table",
    "Teaching My Kid to Play Pool: A Parent's Guide",
    "How I Beat a Professional Pool Player for the First Time",
    "Pool as a Senior Sport: Why I Started Playing at 60",
    "How Pool Made Me a Better Problem Solver at Work",
    "Finding My Community at the Local Pool Hall",
    "How I Stopped Missing Easy Pool Shots",
    "The Moment I Realized Pool Is 80% Mental",
    "How Getting a Quality Pool Cue Changed My Whole Game",
    "From Plastic House Cue to Carbon Fiber: A Player's Transformation",
    "How I Upgraded My Equipment and Saw Immediate Results",
    "Playing Pool in Retirement: Health Benefits and Fun",
    "How Pool Tournaments Taught Me to Handle Pressure",
    "The Best Pool Lesson I Ever Got From a Stranger",
    "Why I Switched to a Low-Deflection Shaft and Never Looked Back",
    "How I Stopped Shanking Banks and Started Sinking Them",
    "My Journey From 3-Ball to 8-Ball Runouts",
    "How I Turned a Pool Hobby Into a Small Business",
    "Playing Pool With Parkinson's: My Adaptive Journey",
    "How Pool Helped Me Recover From a Sports Injury",
    "The Community of Pool: Why It's More Than Just a Game",
    "How I Used Pool to Stay Sharp in My 70s",
    "The Power of Mentorship in Pool: My Coach Changed Everything",
    "A Woman in a Men's Pool Hall: My Experience",
    "How Pool Brought Our Family Together on Game Night",
    "How I Finally Stopped Dogging the 8-Ball",
    "What Playing Pool Taught Me About Patience",
    "How I Improved My Pool Game Without a Coach",
    "My First Runout: What It Felt Like and How I Got There",
    "How Pool Helped Me Manage Stress and Anxiety",
    "Playing Pool Internationally: What I Learned Abroad",
    "How Pool League Transformed My Social Life",
    "The Best Pool Cue I Ever Owned: My Honest Review",
    "Why I Quit Cheap Cues and Invested in Quality",
    "How an Overcomer Pool Cue Upgraded My Precision",
    "Teaching Pool in Schools: My Experience as an Instructor",
    "How I Run a Weekly Pool Night at My Home",
    "The Life Lessons Pool Has Taught Me Over 20 Years",
    "From Casual Player to Certified Pool Instructor",
    "How Pool Became My Favorite Way to Disconnect From Screens",
]

GAME_RULES_TOPICS = [
    "8-Ball Fouls Explained: Ball in Hand, Scratches, and Wrong Ball First",
    "9-Ball Push Out Rule: When and How to Use It",
    "10-Ball Call Shot Rules and Why They Change Strategy",
    "The Three-Foul Rule in 9-Ball and 10-Ball",
    "Cowboy Pool: Rules and Strategy for a Forgotten Classic",
    "Bank Pool Rules: Calling Every Shot Off the Rail",
    "Rotation Pool: How to Play and Score",
    "Cutthroat Pool: Rules for Three or Five Players",
    "Golf on a Pool Table: How to Play Billiards Golf",
    "Seven-Ball Pool: Rules and Smart Openings",
    "Straight Pool Scoring and the Re-Rack Explained",
    "Snooker Rules for Pool Players: Reds, Colors, and Points",
    "English Blackball vs American 8-Ball: Rule Differences",
    "Russian Pyramid Billiards: The Big-Ball Game Explained",
    "Carom Billiards Basics: Straight Rail and Balkline",
    "Racking Rules: Who Racks, How Tight, and Rack Your Own",
    "What Counts as a Legal Break in 8-Ball",
    "Jump Shot Legality: Scooping vs Legal Jumps",
    "Double Hits and Push Shots: How Referees Decide",
    "Calling Your Pocket: Bar Rules vs League Rules",
    "Ball in Hand Behind the Head String vs Anywhere",
    "Frozen Ball Rules on the Rail in 8-Ball and 9-Ball",
    "Slow Play, Shot Clocks, and Extensions in Pro Pool",
    "How Lagging, Coin Tosses, and Alternate Breaks Work",
    "Pool Handicaps for Mixed-Skill Matches at Home",
]

EQUIPMENT_TOPICS = [
    "How to Pick the Right Cue Case for Travel and Protection",
    "Break Cues vs Playing Cues: Do You Really Need Both?",
    "Jump Cues Explained: Length, Tips, and Technique",
    "Choosing Pool Chalk: Brands, Texture, and Cling",
    "Pool Table Cloth Types: Worsted vs Woolen",
    "Pool Table Slate: One-Piece vs Three-Piece",
    "How to Level a Pool Table at Home",
    "Pool Table Cushion Rubber: When It Goes Dead",
    "Pool Balls Explained: Phenolic vs Polyester vs Polyester-Blend",
    "Measles Cue Ball vs Red Circle: Practice Ball Benefits",
    "Cue Gloves: Do They Help Your Stroke?",
    "Cue Extensions: When You Need One",
    "Choosing the Right Cue Length for Your Height",
    "Cue Shaft Diameter: 11.75mm vs 12.5mm vs 13mm",
    "Cue Joint Types: Radial, Uni-Loc, and 3/8-10 Compared",
    "How to Remove Dents and Dings From a Wood Shaft",
    "Cue Tip Tools: Scuffers, Shapers, and Picks",
    "Lighting Your Home Pool Room for Better Play",
    "How Much Space Do You Need for a Pool Table?",
    "Buying a Used Pool Table: What to Inspect",
    "Pool Table Brushes and Cloth Care Routines",
    "Humidity and Your Pool Cue: Preventing Warp",
    "Ball Cleaners and Polishers: Keeping Balls Rolling True",
    "Carbon Fiber vs Maple Shafts: Feel, Deflection, and Durability",
    "What Makes a Pool Cue Worth the Price",
]

PRACTICE_DRILL_TOPICS = [
    "The Line-Up Drill: Straight Pool Practice for Any Player",
    "L Drill for Pool: Building Position Play",
    "Progressive Stop Shot Drill: Distance and Accuracy",
    "The Circle Drill: Running Balls Around the Spot",
    "Ghost 9-Ball Practice: Playing Against a Perfect Opponent",
    "Speed Control Ladder Drill for Pool",
    "Rail Lag Drill: Mastering Pace Off the Cushion",
    "Bank Shot Practice Drills That Build Feel",
    "Kick Shot Drills Using the Diamond System",
    "Draw Shot Drill: From One Diamond to Six",
    "Cue Ball Control Drill: Hitting Targets on the Table",
    "Break Practice Routine for 9-Ball",
    "The Mighty X Drill for Cut Shot Accuracy",
    "Safety Practice Drills for League Players",
    "Three-Ball Runout Drill for Pattern Play",
    "Cluster Break-Out Drill for Straight Pool",
    "Thin Cut Practice: The Rail Cut Drill",
    "Stroke Straightness Drill With a Bottle",
    "Pressure Practice: Adding Stakes to Your Drills",
    "Weekly Pool Practice Plan for Busy Players",
    "Warm-Up Drills to Do in Ten Minutes Before a Match",
    "Position Zones Drill: Thinking in Areas, Not Spots",
    "Combination Shot Drills That Build Confidence",
    "Practice Games You Can Play Alone",
    "How to Track Your Pool Practice and Measure Progress",
]

MENTAL_GAME_TOPICS = [
    "Visualization for Pool: Seeing the Shot Before You Shoot",
    "How to Bounce Back After a Missed Easy Shot",
    "Playing Against Someone Better Than You",
    "Managing Tournament Day Nerves",
    "Focus Between Innings: What to Do in the Chair",
    "Breathing Techniques for Pool Under Pressure",
    "Avoiding Overthinking on the Pool Table",
    "Building Confidence Through Routine",
    "How to Handle Sharking and Gamesmanship",
    "Staying Patient in Long Safety Battles",
    "Goal Setting for Pool Players",
    "Learning From Losses: A Post-Match Review Method",
    "The Flow State in Pool: How to Find It",
    "Dealing With Slumps in Your Pool Game",
    "Playing to Win vs Playing Not to Lose",
    "Self-Talk That Helps (and Hurts) Your Pool Game",
    "How to Stay Calm on the Hill",
    "Shot Commitment: Ending Second Guessing",
    "Pool Etiquette and Sportsmanship That Wins Respect",
    "Physical Fitness for Pool Players",
]

HISTORY_CULTURE_TOPICS = [
    "The History of Billiards: From Lawn Game to Pool Hall",
    "How 8-Ball Became the World's Most Popular Pool Game",
    "The Rise of 9-Ball as a Professional Game",
    "Why Pool Tables Have Diamonds",
    "The Story Behind the Cue Ball's Design",
    "How Pool Cues Evolved From Maces to Carbon Fiber",
    "Pool Halls in American Culture",
    "Pool in the Movies: What Films Get Right and Wrong",
    "The Origins of Snooker",
    "How Pool Became a Bar Staple",
    "Women in Pool: A Look at the Game's Growth",
    "The History of Pool Table Cloth Colors",
    "Famous Pool Shots That Changed How People Play",
    "How Pool Leagues Started and Grew",
    "Pool Around the World: How Cue Sports Differ by Country",
    "The Evolution of the Pool Rack",
    "Cue Making as a Craft: Traditions and Techniques",
    "How Television Changed Professional Pool",
    "The Language of Pool: Slang Every Player Should Know",
    "The Future of Pool: Technology, Training Apps, and Streaming",
]

TOPICS_BY_CATEGORY = {
    "pool_tips": POOL_TIPS_TOPICS,
    "cue_technique": CUE_TECHNIQUE_TOPICS,
    "success_story": SUCCESS_STORY_TOPICS,
    "game_rules": GAME_RULES_TOPICS,
    "equipment": EQUIPMENT_TOPICS,
    "practice_drills": PRACTICE_DRILL_TOPICS,
    "mental_game": MENTAL_GAME_TOPICS,
    "history_culture": HISTORY_CULTURE_TOPICS,
}

# Prompt context per category (keys are the valid category names)
CATEGORY_CONTEXT = {
    "pool_tips": "This is a pool tips and strategy article for players looking to improve their game.",
    "cue_technique": "This is a cue holding and stroke technique article focused on physical mechanics.",
    "success_story": "This is a first-person style success story or motivational article about pool.",
    "game_rules": "This is a rules and game-variants article that explains how a pool game is played and scored.",
    "equipment": "This is an equipment and care article about cues, tables, balls, and accessories.",
    "practice_drills": "This is a practice drill article with step-by-step setups players can run on their own.",
    "mental_game": "This is a mental game article about focus, pressure, and mindset in pool.",
    "history_culture": "This is a pool history and culture article. Keep dates and facts general unless you are certain.",
}

# Share of runs that ask the LLM for a brand-new topic instead of using the lists
LLM_TOPIC_CHANCE = 0.15
# Titles this similar to an existing one count as a repeat
SIMILARITY_LIMIT = 0.75
# Generate → moderate attempts before giving up on this run
MAX_ATTEMPTS = 3

# ─────────────────────────────────────────────────────────────────────────────
# AUTHOR NAME POOLS
# ─────────────────────────────────────────────────────────────────────────────

FEMALE_FIRST_NAMES = [
    "Emma", "Olivia", "Sophia", "Isabella", "Ava", "Mia", "Charlotte", "Amelia",
    "Harper", "Evelyn", "Abigail", "Emily", "Elizabeth", "Sofia", "Avery", "Ella",
    "Scarlett", "Grace", "Chloe", "Victoria", "Riley", "Aria", "Lily", "Aubrey",
    "Zoey", "Penelope", "Luna", "Layla", "Nora", "Hannah", "Lillian", "Addison",
    "Camila", "Madison", "Eleanor", "Paisley", "Stella", "Violet", "Claire", "Savannah",
    "Audrey", "Bella", "Aurora", "Anna", "Samantha", "Caroline", "Genesis", "Aaliyah",
    "Kennedy", "Kinsley", "Allison", "Maya", "Sarah", "Natalie", "Leah", "Hailey",
    "Kylie", "Gabriella", "Brooklyn", "Peyton", "Taylor", "Alexa", "Naomi", "Elena",
]

MALE_FIRST_NAMES = [
    "Liam", "Noah", "Oliver", "Elijah", "James", "William", "Benjamin", "Lucas",
    "Henry", "Alexander", "Mason", "Michael", "Ethan", "Daniel", "Jacob", "Logan",
    "Jackson", "Sebastian", "Jack", "Aiden", "Owen", "Samuel", "Matthew", "Joseph",
    "Carter", "Wyatt", "John", "Dylan", "Luke", "Gabriel", "Anthony",
    "Isaac", "Grayson", "Julian", "Levi", "Christopher", "Joshua", "Andrew", "Lincoln",
    "Ryan", "Nathan", "Aaron", "Adrian", "Christian", "Cameron", "Eli", "Ian",
    "Landon", "Connor", "Thomas", "Hunter", "Charles", "Austin", "Jordan", "Jason",
    "Caleb", "Tyler", "Kevin", "Brandon", "Adam", "Robert", "Eric", "Marcus",
]

LAST_NAMES = [
    "Anderson", "Bennett", "Brooks", "Campbell", "Carter", "Collins", "Cooper", "Davis",
    "Edwards", "Evans", "Foster", "Gray", "Green", "Hall", "Harris", "Hughes", "Jackson",
    "Johnson", "Jones", "Lewis", "Miller", "Mitchell", "Moore", "Morgan", "Murphy",
    "Nelson", "Parker", "Peterson", "Phillips", "Reed", "Reynolds", "Richardson",
    "Roberts", "Robinson", "Rogers", "Ross", "Russell", "Sanders", "Scott", "Smith",
    "Stewart", "Taylor", "Thomas", "Thompson", "Turner", "Walker", "Ward", "Watson",
    "White", "Williams", "Wilson", "Wood", "Wright", "Young", "Adams", "Baker", "Clark",
    "Garcia", "Martinez", "Rodriguez", "Hernandez", "Lopez", "Gonzalez", "Perez",
    "Ramirez", "Torres", "Flores", "Rivera", "Gomez", "Diaz", "Reyes", "Cruz",
    "Martin", "Bernard", "Simon", "Laurent", "Moreau", "Rossi", "Ferrari", "Bianchi",
    "Müller", "Schmidt", "Schneider", "Fischer", "Weber", "Meyer", "Wagner",
]

POOL_OCCUPATIONS = [
    "Pool Coach",
    "Billiards Instructor",
    "Pool Hall Manager",
    "Competitive Pool Player",
    "Cue Sports Enthusiast",
    "Billiards Writer & Coach",
    "Pool League Organizer",
    "Professional Pool Player",
    "Recreational Pool Champion",
    "Cue Sports Analyst",
]

AUTHOR_LOCATIONS = [
    "New York, NY", "Los Angeles, CA", "Houston, TX",
    "Chicago, IL", "Phoenix, AZ", "Dallas, TX",
    "San Antonio, TX", "San Diego, CA", "Austin, TX",
    "Las Vegas, NV",
]

AUTHOR_EDUCATION = [
    "Bachelor's in Physical Education",
    "Certified Billiards Instructor",
    "Self-Taught — 15+ Years Competition",
    "APA Master Certified Coach",
    "BCA Certified Instructor",
]


def log_exception(message: str, exc: Exception) -> None:
    """Print an error line followed by the traceback."""
    print(f"   ❌ {message}: {exc}")
    traceback.print_exc()


# ─────────────────────────────────────────────────────────────────────────────
# LLM INTERFACE
# ─────────────────────────────────────────────────────────────────────────────

def build_article_prompt(category: str, topic: str, include_promo: bool,
                         feedback: Optional[list[str]] = None) -> str:
    promo_instruction = ""
    if include_promo:
        promo_instruction = (
            "\n\n**PROMOTION (natural, not salesy):** Include a single natural paragraph "
            "somewhere in the article (not at the very end) that subtly recommends "
            f"the Overcomer Pool Cue from {SITE_URL}. Mention the carbon fiber shaft, "
            "stainless steel joint, and precision craftsmanship. Link text should read "
            f"'Overcomer Pool Cue' with the URL {SITE_URL}. Keep it helpful, not pushy."
        )

    feedback_instruction = ""
    if feedback:
        feedback_instruction = (
            "\n\n**A previous draft was rejected by the editor for these reasons. "
            "Fix them in this version:**\n" + "\n".join(f"- {f}" for f in feedback)
        )

    category_context = CATEGORY_CONTEXT.get(category, "This is a pool and billiards article.")

    return f"""You are an expert pool and billiards writer creating SEO-optimized blog content for overcomerpoolcue.com.

{category_context}

**Article Title:** {topic}

**Requirements:**
- Minimum 1500 words (aim for 1600-1800 for competitive SEO)
- Use proper heading structure: one H1 (the title), multiple H2 subheadings, and H3 sub-sections where appropriate
- Write in clear, engaging, informative prose — not bullet-point-heavy
- Include actionable tips, real examples, and expert insights
- Naturally incorporate relevant keywords (pool cue, billiards, cue ball control, etc.)
- Never repeat a sentence or restate the same point in different sections
- Do not invent statistics, studies, or quotes from real people
- Do not include links to any website other than the one named below (if any)
- Keep it family-friendly
- Write a compelling meta description (150-160 characters) at the very top labeled "META:"
- Generate a clean URL slug labeled "SLUG:" (lowercase, hyphens, no special chars)
- Format the body in Markdown{promo_instruction}{feedback_instruction}

**Output format (EXACTLY):**
META: <your 150-160 char meta description here>
SLUG: <url-slug-here>

# {topic}

<full article body in Markdown, 1500+ words>
"""


async def generate_topic_from_llm(category: str, avoid_titles: list[str]) -> Optional[str]:
    """Ask the LLM for a fresh topic in `category` that is unlike `avoid_titles`."""
    recent = "\n".join(f"- {t}" for t in avoid_titles[:60])
    prompt = (
        "You are a content strategist for a pool cue website (overcomerpoolcue.com). "
        f"{CATEGORY_CONTEXT[category]}\n"
        "Suggest ONE highly specific, SEO-friendly blog article title for this category. "
        "It must cover a different subject from every title below.\n\n"
        f"Existing titles:\n{recent or '- (none yet)'}\n\n"
        'Respond with ONLY a JSON object: {"topic": "The Article Title Here"}'
    )
    raw = await llm.generate(prompt, temperature=0.9, max_tokens=200, json_mode=True)
    if not raw:
        return None
    match = re.search(r'"topic"\s*:\s*"([^"]{10,200})"', raw)
    return match.group(1).strip() if match else None


# ─────────────────────────────────────────────────────────────────────────────
# ARTICLE PARSING
# ─────────────────────────────────────────────────────────────────────────────

def _slug_chars(text: str) -> str:
    """Lowercase, spaces to hyphens, drop anything not [a-z0-9-]."""
    return re.sub(r"[^a-z0-9-]", "", text.lower().replace(" ", "-"))


def parse_article_output(raw: str, fallback_title: str) -> dict:
    """
    Parse LLM output into structured fields.
    Returns dict with keys: meta_description, slug, title, body
    """
    lines = raw.strip().splitlines()
    meta_description = ""
    slug = ""
    body_lines = []
    found_meta = False
    found_slug = False

    for line in lines:
        stripped = line.strip()
        if not found_meta and stripped.upper().startswith("META:"):
            meta_description = stripped[5:].strip()[:320]
            found_meta = True
            continue
        if not found_slug and stripped.upper().startswith("SLUG:"):
            slug = _slug_chars(stripped[5:].strip())
            found_slug = True
            continue
        body_lines.append(line)

    body = "\n".join(body_lines).strip()

    # Extract H1 as title if present
    title = fallback_title
    h1_match = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
    if h1_match:
        title = h1_match.group(1).strip()

    # Ensure slug
    if not slug:
        slug = re.sub(r"-+", "-", _slug_chars(title)).strip("-")

    # Word count check
    word_count = len(body.split())
    if word_count < 1000:
        print(f"   ⚠️  Article is only {word_count} words (expected 1500+)")
    else:
        print(f"   📝 Article word count: {word_count} words")

    return {
        "title": title,
        "slug": slug,
        "meta_description": meta_description,
        "body": body,
    }


def make_unique_slug(base_slug: str, existing_slugs: set[str]) -> str:
    """Append a random suffix if slug already exists."""
    slug = base_slug
    while slug in existing_slugs:
        slug = f"{base_slug}-{secrets.token_hex(3)}"
    return slug


# ─────────────────────────────────────────────────────────────────────────────
# UNSPLASH
# ─────────────────────────────────────────────────────────────────────────────

def extract_search_terms(title: str) -> str:
    """Extract meaningful keywords from article title for Unsplash query."""
    # Remove common stop words and keep pool-relevant keywords
    stop_words = {
        "how", "to", "a", "an", "the", "and", "or", "for", "in", "of",
        "on", "at", "by", "is", "are", "was", "were", "be", "been", "with",
        "from", "that", "this", "your", "my", "our", "every", "when",
        "what", "why", "which", "should", "you", "do", "can", "vs",
        "about", "into", "through", "without", "during",
    }
    words = re.sub(r"[^a-zA-Z\s]", "", title.lower()).split()
    keywords = [w for w in words if w not in stop_words and len(w) > 2]

    # Always append billiards for relevance
    base = " ".join(keywords[:4])
    return f"{base} billiards pool cue"


async def fetch_unsplash_image(title: str) -> Optional[str]:
    """Fetch a relevant image URL from Unsplash matching the article title."""
    if not UNSPLASH_ACCESS_KEY:
        print("   ⚠️  UNSPLASH_ACCESS_KEY not set, skipping image fetch")
        return None

    # Try progressively broader queries until we get a result
    title_query = extract_search_terms(title)
    queries_to_try = [
        title_query,
        "billiards pool cue table",
        "pool billiards game",
    ]

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            for query in queries_to_try:
                print(f"   🔍 Unsplash query: '{query}'")
                resp = await client.get(
                    "https://api.unsplash.com/search/photos",
                    params={
                        "query": query,
                        "per_page": 10,
                        "orientation": "landscape",
                        "content_filter": "high",
                    },
                    headers={"Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}"},
                )
                if resp.status_code != 200:
                    print(f"   ⚠️  Unsplash returned HTTP {resp.status_code}")
                    return None

                results = resp.json().get("results", [])
                if results:
                    photo = random.choice(results[:5])
                    url = photo["urls"]["regular"]
                    print(f"   🖼️  Image found: {url[:60]}...")
                    return url

                print(f"   ⚠️  No results for '{query}', trying broader query...")

            print("   ⚠️  All Unsplash queries exhausted")
            return None

    except Exception as e:
        print(f"   ⚠️  Unsplash fetch error: {e}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# DATABASE OPERATIONS
# ─────────────────────────────────────────────────────────────────────────────

async def load_post_history() -> list[tuple[str, Optional[str], datetime]]:
    """Every post (published or held back) as (title, category, created_at), newest first."""
    async with async_session_maker() as db:
        result = await db.execute(
            select(BlogPost.title, BlogPost.category, BlogPost.created_at)
            .order_by(BlogPost.created_at.desc())
        )
        return [tuple(row) for row in result]


async def latest_published_at() -> Optional[datetime]:
    async with async_session_maker() as db:
        result = await db.execute(
            select(func.max(BlogPost.created_at)).where(BlogPost.is_published.is_(True))
        )
        return result.scalar_one_or_none()


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def is_repeat(topic: str, used_titles: list[str]) -> bool:
    t = _norm_title(topic)
    return any(
        t == u or difflib.SequenceMatcher(None, t, u).ratio() >= SIMILARITY_LIMIT
        for u in used_titles
    )


def pick_category(history: list[tuple[str, Optional[str], datetime]]) -> list[str]:
    """Categories ordered by how long since their last article (never-used first)."""
    last_used: dict[str, datetime] = {}
    for _title, category, created_at in history:
        if category and category not in last_used:
            last_used[category] = created_at
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    categories = list(TOPICS_BY_CATEGORY)
    random.shuffle(categories)  # random tie-break among never-used categories
    return sorted(categories, key=lambda c: last_used.get(c, epoch))


async def select_topic(history: list[tuple[str, Optional[str], datetime]]) -> tuple[str, str]:
    """Choose (category, topic) that rotates categories and never repeats a title."""
    used = [_norm_title(title) for title, _c, _d in history]
    all_titles = [title for title, _c, _d in history]

    for category in pick_category(history):
        unused = [t for t in TOPICS_BY_CATEGORY[category] if not is_repeat(t, used)]
        if unused and random.random() >= LLM_TOPIC_CHANCE:
            return category, random.choice(unused)

        # List used up (or a fresh-topic run): ask the LLM for something new
        for _ in range(3):
            topic = await generate_topic_from_llm(category, all_titles)
            if topic and not is_repeat(topic, used):
                print("   💡 LLM suggested a fresh topic")
                return category, topic
        if unused:
            return category, random.choice(unused)
        print(f"   ⚠️  No new topic available for {category}, trying the next category")

    raise RuntimeError("no unused topic in any category")


async def _get_post(db, post_id: int) -> Optional[BlogPost]:
    result = await db.execute(select(BlogPost).where(BlogPost.id == post_id))
    return result.scalar_one_or_none()


async def get_or_create_article_bot() -> int:
    """Get or create the article_bot user. Returns user ID."""
    async with async_session_maker() as db:
        result = await db.execute(
            select(User).where(User.username == ARTICLE_BOT_USERNAME)
        )
        bot = result.scalar_one_or_none()
        if bot:
            return bot.id

        print("   🤖 Creating article_bot user...")
        bot = User(
            username=ARTICLE_BOT_USERNAME,
            email=f"{ARTICLE_BOT_USERNAME}@overcomerpoolcue.internal",
            hashed_password=get_password_hash(ARTICLE_BOT_PASSWORD),
            is_active=False,
        )
        db.add(bot)
        await db.commit()
        await db.refresh(bot)
        print(f"   ✅ article_bot created (ID: {bot.id})")
        return bot.id


async def publish_article(
    bot_id: int,
    title: str,
    slug: str,
    body: str,
    meta_description: str,
    category: str,
    is_published: bool = True,
) -> Optional[int]:
    """Insert the blog post as article_bot. Returns post ID or None."""
    try:
        async with async_session_maker() as db:
            # Check slug uniqueness
            result = await db.execute(select(BlogPost.slug))
            existing_slugs = {row[0] for row in result}
            unique_slug = make_unique_slug(slug, existing_slugs)

            post = BlogPost(
                title=title,
                slug=unique_slug,
                body=body,
                meta_description=meta_description,
                category=category,
                author_id=bot_id,
                is_published=is_published,
            )
            db.add(post)
            await db.commit()
            await db.refresh(post)
            state = "published" if is_published else "held back as unpublished draft"
            print(f"   ✅ Post {state}: [ID {post.id}] '{title[:60]}'")
            return post.id

    except Exception as e:
        log_exception("Error publishing post", e)
        return None


async def inject_featured_image(post_id: int, title: str) -> bool:
    """Fetch and inject a featured image for the given post."""
    image_url = await fetch_unsplash_image(title)
    if not image_url:
        return False

    try:
        async with async_session_maker() as db:
            post = await _get_post(db, post_id)
            if not post:
                print(f"   ⚠️  Post ID {post_id} not found for image injection")
                return False
            post.featured_image = image_url
            await db.commit()
            print("   ✅ Featured image injected")
            return True
    except Exception as e:
        print(f"   ❌ Error injecting image: {e}")
        return False


async def create_fake_author(db) -> Optional[int]:
    """Create a deactivated fake human author. Returns user ID or None."""
    try:
        is_female = random.random() < 0.6
        first_name = random.choice(FEMALE_FIRST_NAMES if is_female else MALE_FIRST_NAMES)
        last_name = random.choice(LAST_NAMES)
        gender = "female" if is_female else "male"
        occupation = random.choice(POOL_OCCUPATIONS)

        username = f"{first_name.lower()}_{last_name.lower()}_{random.randint(1000, 9999)}"
        email = f"{username}@overcomerpoolcue-author.internal"

        print(f"   👤 Creating author: {first_name} {last_name} ({gender}, {occupation})")

        user = User(
            username=username,
            email=email,
            hashed_password=get_password_hash(secrets.token_urlsafe(24)),
            is_active=False,
        )
        db.add(user)
        await db.flush()

        profile = Profile(
            user_id=user.id,
            first_name=first_name,
            last_name=last_name,
            age=random.randint(28, 45),
            gender=gender,
            location=random.choice(AUTHOR_LOCATIONS),
            bio=(
                f"{first_name} {last_name} is a {occupation.lower()} with over "
                f"{random.randint(8, 20)} years of experience in competitive pool and billiards. "
                f"Passionate about helping players at all levels improve their game."
            ),
            occupation=occupation,
            education=random.choice(AUTHOR_EDUCATION),
        )
        db.add(profile)
        await db.flush()
        print(f"   ✅ Author created: {first_name} {last_name} (ID: {user.id})")
        return user.id

    except Exception as e:
        log_exception("Error creating author", e)
        return None


async def reassign_author(post_id: int) -> bool:
    """Replace article_bot with a new fake human author on the given post."""
    try:
        async with async_session_maker() as db:
            post = await _get_post(db, post_id)
            if not post:
                print(f"   ⚠️  Post ID {post_id} not found for author reassignment")
                return False

            new_author_id = await create_fake_author(db)
            if not new_author_id:
                return False

            # created_at has no onupdate, so the publication timestamp is kept
            original_created_at = post.created_at
            post.author_id = new_author_id

            await db.commit()
            print(f"   ✅ Author reassigned (created_at preserved: {original_created_at})")
            return True

    except Exception as e:
        log_exception("Error reassigning author", e)
        return False


# ─────────────────────────────────────────────────────────────────────────────
# MAIN PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

async def write_and_moderate(category: str, topic: str, include_promo: bool):
    """Generate the article, moderating each draft and retrying with the editor's notes.
    Returns (article, verdict); article is None if the LLM never answered."""
    article, verdict, feedback = None, None, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"   ✍️  Draft {attempt}/{MAX_ATTEMPTS}...")
        raw_output = await llm.generate(build_article_prompt(category, topic, include_promo, feedback))
        if not raw_output:
            print("   ❌ LLM generation failed")
            return article, verdict
        article = parse_article_output(raw_output, topic)
        # Store the chosen topic as the title so repeat detection compares like with like
        article["title"] = topic
        article["body"] = re.sub(r"^#\s+.+$", lambda _m: f"# {topic}", article["body"],
                                 count=1, flags=re.MULTILINE)
        print("   🛡️  Moderating draft...")
        verdict = await moderator.moderate_article(
            article["title"], article["body"], article["meta_description"]
        )
        print(f"   🛡️  {verdict.summary()}")
        if verdict.approved:
            break
        feedback = verdict.reasons
    return article, verdict


async def run_pipeline(dry_run: bool = False) -> bool:
    """Execute one full article generation cycle. Returns True if an article was published."""
    print()
    print("=" * 65)
    print("  🎱 OVERCOMER POOL CUE — ARTICLE GENERATOR" + ("  [DRY RUN]" if dry_run else ""))
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 65)

    # ── Step 1: Select topic ───────────────────────────────────────────────
    print("\n[1/5] Selecting topic...")
    history = await load_post_history()
    category, topic = await select_topic(history)
    print(f"   🎯 Selected: [{category}] {topic}")

    # 20% chance: include product promotion
    include_promo = random.random() < 0.20
    if include_promo:
        print("   💰 This article will include a product promotion")

    # ── Step 2: Generate + moderate ────────────────────────────────────────
    print("\n[2/5] Generating and moderating article via LLM...")
    article, verdict = await write_and_moderate(category, topic, include_promo)
    if not article:
        print("   ❌ No article generated. Aborting pipeline.")
        return False
    print(f"   📄 Title:  {article['title']}")
    print(f"   🔗 Slug:   {article['slug']}")
    print(f"   📝 Meta:   {article['meta_description'][:80]}...")
    approved = bool(verdict and verdict.approved)

    if dry_run:
        print("\n   🧪 Dry run: nothing written to the database. Article preview:\n")
        print("\n".join(article["body"].splitlines()[:40]))
        print(f"\n   ... ({len(article['body'].split())} words total)")
        return approved

    # ── Step 3: Save to database ───────────────────────────────────────────
    bot_id = await get_or_create_article_bot()
    if not approved:
        # Keep the rejected draft unpublished so the topic isn't retried in a
        # loop and the draft can be reviewed by hand.
        print("\n[3/5] Moderator rejected every draft; saving the last one as unpublished...")
        await publish_article(
            bot_id=bot_id, title=article["title"], slug=article["slug"],
            body=article["body"], meta_description=article["meta_description"],
            category=category, is_published=False,
        )
        return False

    print("\n[3/5] Publishing approved article to database...")
    post_id = await publish_article(
        bot_id=bot_id,
        title=article["title"],
        slug=article["slug"],
        body=article["body"],
        meta_description=article["meta_description"],
        category=category,
    )
    if not post_id:
        print("   ❌ Failed to publish article. Aborting pipeline.")
        return False

    # ── Step 4: Fetch & inject featured image ──────────────────────────────
    print("\n[4/5] Fetching featured image from Unsplash...")
    image_success = await inject_featured_image(post_id, article["title"])
    if not image_success:
        print("   ⚠️  Featured image step failed (post is live without image)")

    # ── Step 5: Assign human author ────────────────────────────────────────
    print("\n[5/5] Assigning fake human author...")
    author_success = await reassign_author(post_id)
    if not author_success:
        print("   ⚠️  Author reassignment failed (article_bot remains as author)")

    # ── Summary ────────────────────────────────────────────────────────────
    print()
    print("=" * 65)
    if image_success and author_success:
        print("  ✅ PIPELINE COMPLETE — Article, image, and author all set")
    elif image_success:
        print("  ⚠️  PARTIAL — Article + image OK, author assignment failed")
    elif author_success:
        print("  ⚠️  PARTIAL — Article + author OK, image fetch failed")
    else:
        print("  ⚠️  ARTICLE PUBLISHED — Image and author steps failed")
    print(f"  🔗 Slug: /blog/{article['slug']}")
    print("=" * 65)
    return True


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

# After a failed run (LLM down, every draft rejected), try again this soon
RETRY_SECONDS = 3600


async def run_forever(interval_hours: float):
    """Publish an article whenever the newest published one is older than the interval.

    Based on the database rather than a fixed timer, so restarts neither skip a
    day nor publish extra articles, and a failed run is retried an hour later.
    """
    interval = timedelta(hours=interval_hours)
    print(f"🔄 Continuous mode: at least one article every {interval_hours:g} hour(s)")
    while True:
        try:
            last = await latest_published_at()
            now = datetime.now(timezone.utc)
            due = (last + interval) if last else now
            if now >= due:
                if await run_pipeline():
                    continue  # recompute the next due time from the new article
                wait = RETRY_SECONDS
            else:
                wait = (due - now).total_seconds()
        except Exception as e:
            log_exception("Generator run failed", e)
            wait = RETRY_SECONDS
        print(f"\n⏰ Next check in {wait / 3600:.1f} hour(s)")
        await asyncio.sleep(max(wait, 60))


async def main_async(args):
    # Initialize DB tables
    await init_db()

    if args.dry_run:
        print("🧪 Dry run: generate and moderate one article, write nothing")
        await run_pipeline(dry_run=True)
    elif args.test:
        print("🧪 Test mode: publishing one article now")
        await run_pipeline()
    else:
        await run_forever(args.interval)


def main():
    parser = argparse.ArgumentParser(description="Overcomer Pool Cue — SEO Article Generator")
    parser.add_argument("--test", action="store_true", help="Publish one article now and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="Generate and moderate one article, print it, write nothing")
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.getenv("ARTICLE_INTERVAL_HOURS", "24")),
        help="Most hours allowed between published articles (default: 24)",
    )
    args = parser.parse_args()

    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
