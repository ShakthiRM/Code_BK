import json

with open("local.settings.json", "r") as file:
    local_settings = json.load(file)

with open(".env", 'w') as env_file:
    for i,j in local_settings['Values'].items():
        env_file.write(f"{i}={j}\n")