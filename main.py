import discord_vr
import discord
from discord.ext import commands
import sqlite3
import json
import random
import os

from config import * # make the config a module cause im lazy

MAX_MESSAGE_LENGTH = 2000

conn = sqlite3.connect(os.path.join("data", "messages.db"))
cursor = conn.cursor()

jsonfile = open(os.path.join("data", "data.json"), "r+")
jsondata = json.load(jsonfile)
jsonfile.seek(0)
def writeJson():
    jsonfile.seek(0)
    json.dump(jsondata, jsonfile, indent=4)
    jsonfile.truncate()
    print("Saved JSON!")

cursor.execute("CREATE TABLE IF NOT EXISTS messages (guildid TINYTEXT, id TINYTEXT, content TEXT)")


# Markov chain implementation originally made by maeve at http://markov.les.bi/
# ported from JavaScript to Python

def getCorpus(guildid=None):
    if LIMIT:
        limitStr = " LIMIT "+LIMIT
    else:
        limitStr = ""

    corpus = []
    if guildid:
            cursor.execute("SELECT * FROM messages WHERE guildid = ? ORDER BY RANDOM()"+limitStr, (str(guildid),))
    else:
        cursor.execute("SELECT * FROM messages ORDER BY RANDOM()"+limitStr)
    result = cursor.fetchall()
    for row in result:
        corpus.append({"id": int(row[1]), "text": row[2]})
    return corpus

START = None
END = object()

def buildChain(corpus, order):
    chain = {}
    for entry in corpus:
        words = ([START] * order) + entry["text"].split(" ") + [END]
        for i in range(order, len(words), 1):
            key = json.dumps(words[i - order:i])
            choices = chain[key] if key in chain else None
            if not choices:
                choices = { "total": 0, "next": {} }
                chain[key] = choices
            nextChoices = words[i]
            transition = choices["next"][nextChoices] if nextChoices in choices["next"] else None
            if not transition:
                transition = { "count": 0, "sources": [] } # so sources is supposed to be a Set() which doesnt have duplicates
                choices["next"][nextChoices] = transition
            choices["total"] += 1
            transition["count"] += 1
            if nextChoices != END:
                transition["sources"].append({entry["id"], entry["text"]})
    return chain

def pickWeighted(choices):
    remaining = random.random() * choices["total"]
    for word, choicedata in choices["next"].items():
        remaining -= choices["next"][word]["count"]
        if remaining < 0:
            return word
    return END

def generateMessage(chain, order):
    state = [START] * order
    text = ""
    words = []
    while True:
        choices = chain[json.dumps(state)] if json.dumps(state) in chain else None
        if not choices:
            break
        nextChoice = pickWeighted(choices)
        if nextChoice == END:
            break
        trial = f"{text} {nextChoice}" if text else nextChoice
        if len(trial) > MAX_MESSAGE_LENGTH:
            break
        text = trial
        words.append({"text": nextChoice, "sources": choices["next"][nextChoice]["sources"]})
        state.pop(0)
        state.append(nextChoice)
    return [text, words]

def createMessage(order, guildid=None):
    corpus = getCorpus(guildid=guildid)
    chain = buildChain(corpus, order)
    generated = generateMessage(chain, order)
    return generated




intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix='m+', intents=intents, owner_id=1410430213741088919)

@bot.event
async def on_ready():
    print(f'Logged on as {bot.user}!')
    await bot.tree.sync(guild=bot.get_guild(1458644730253545628)) # quicker guild sync for testing
    print("Synced to guild")
    await bot.tree.sync()
    print("Synced!")

@bot.event
async def on_message(message):
    print(f'Message from {message.author} in {message.guild.id}: {message.content}')
    
    if (
        not message.author.id == bot.user.id
        and message.channel.id in jsondata["guilds"][str(message.guild.id)]["watchedchannels"]
        and message.content and not message.content.startswith("m+")
    ):
        print("Adding to database")
        cursor.execute("INSERT INTO messages (guildid, id, content) VALUES (?, ?, ?)", (str(message.guild.id), str(message.id), message.content))
        conn.commit()
    
        probability = jsondata["guilds"][str(message.guild.id)]["probability"]
        if random.random() * 100 <= probability:
            await message.channel.send(content=createMessage(ORDER, guildid=message.guild.id)[0])
    
    await bot.process_commands(message)

@bot.hybrid_command(name="sync", description="Sync slash commands")
@commands.is_owner()
@commands.guild_only()
async def sync(ctx: commands.Context):
    print("!!!")
    ctx.bot.tree.clear_commands(guild=ctx.guild)
    print("cleared")
    ctx.bot.tree.copy_global_to(guild=ctx.guild)
    print("copied")
    synced = await ctx.bot.tree.sync(guild=ctx.guild)
    print("synced")
    print(synced)
    await ctx.send(f"Synced {len(synced)} commands", mention_author=False)

@bot.hybrid_command(
    name="trigger",
    description="Generate and send a message."
)
async def trigger(ctx: commands.Context):
    await ctx.send(createMessage(ORDER, guildid=ctx.guild.id)[0])

@bot.hybrid_command(
    name="strigger",
    description="Generate a message and send it to you privately."
)
async def strigger(ctx: commands.Context):
    await ctx.send(createMessage(ORDER, guildid=ctx.guild.id)[0], ephemeral=True)

@bot.hybrid_group(name="channels")
@commands.has_permissions(manage_guild=True)
async def channelsGroup(ctx: commands.Context):
    pass

@channelsGroup.command(
    name="add",
    description="Add a channel to the bot's watchlist.",
)
async def channelsAdd(ctx: commands.Context, channel: discord.abc.GuildChannel):
    if channel.id not in jsondata["guilds"][str(ctx.guild.id)]["watchedchannels"]:
        jsondata["guilds"][str(ctx.guild.id)]["watchedchannels"].append(channel.id)
        writeJson()

        embed = discord.Embed(
            colour=discord.Colour.from_str("#1eff1e"),
            title="Channel added successfully!",
            description=f"Now watching for messages in {channel.mention}."
        )
        await ctx.send(embed=embed, ephemeral=True)
    else:
        embed = discord.Embed( # cant recreate original error that occurs, it instead tells me i need plus for >1 channels.
            colour=discord.Colour.from_str("#e1dd00"),
            title="Already added!",
            description="Already watching for messages in that channel.\n\n" + \
                f"Try a different channel instead."
        )
        await ctx.send(embed=embed, ephemeral=True)

@channelsGroup.command(
    name="list",
    description="View all of the channels watched in this server.",
)
async def channelsList(ctx: commands.Context):
    watchedchannels = jsondata["guilds"][str(ctx.guild.id)]["watchedchannels"]
    if watchedchannels:
        description = ""
        for id in watchedchannels:
            channel = bot.get_channel(id)
            description += f":small_blue_diamond: {channel.mention}\n"
        embed = discord.Embed(
            colour=discord.Colour.from_str("#0aadff"),
            title="Channels watched",
            description=description
        )
        await ctx.send(embed=embed, ephemeral=True)
    else:
        embed = discord.Embed(
            colour=discord.Colour.from_str("#e1dd00"),
            title="No channels watched!",
            description="Currently not watching for messages in any channel.\n\n" + \
                f"Try adding a channel with `/channels add`."
        )
        await ctx.send(embed=embed, ephemeral=True)

@channelsGroup.command(
    name="remove",
    description="Remove a channel from nMarkov's watchlist."
)
async def channelsRemove(ctx: commands.Context, channel: discord.abc.GuildChannel):
    if channel.id in jsondata["guilds"][str(ctx.guild.id)]["watchedchannels"]:
        jsondata["guilds"][str(ctx.guild.id)]["watchedchannels"].remove(channel.id)
        writeJson()

        embed = discord.Embed(
            colour=discord.Colour.from_str("#1eff1e"),
            title="Channel removed successfully!",
            description="No longer watching for messages in that channel."
        )
    
        await ctx.send(embed=embed, ephemeral=True)
    else:
        embed = discord.Embed(
            colour=discord.Colour.from_str("#e1dd00"),
            title="Channel not watched!",
            description="The bot wasn't watching that channel in the first place."
        )

        await ctx.send(embed=embed, ephemeral=True)

@bot.hybrid_command(
    name="setprobability",
    description="Set the probability for this server."
)
async def setprobability(ctx: commands.Context, probability: float):
    probability = round(probability, 2)

    jsondata["guilds"][str(ctx.guild.id)]["probability"] = probability

    embed = discord.Embed(

        colour=discord.Colour.from_str("#1eff1e"),
        description=f"The probability was set to `{probability}%`."
    )
    
    await ctx.send(embed=embed, ephemeral=True)

try:
    bot.run(TOKEN)
finally:
    conn.close()
    writeJson()
