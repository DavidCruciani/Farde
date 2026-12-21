import argparse
from app import create_app

app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Farde wiki")
    parser.add_argument("-i", "--init_db", action="store_true", help="Create missing tables and exit")
    args = parser.parse_args()
    if not args.init_db:
        app.run(host=app.config["FLASK_URL"], port=app.config["FLASK_PORT"])
