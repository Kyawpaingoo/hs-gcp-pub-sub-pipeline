import base64
import json
import requests
import functions_framework
from google.cloud import language_v1
from google.cloud import secretmanager
from google.cloud import bigquery

PROJECT_ID = 'feedback-topic'
SLACK_CHANNEL = "#support"
BQ_TABLE_ID = f"{PROJECT_ID}.feedback_data.feedback_topic_table"
SECRET_NAME = f"projects/{PROJECT_ID}/secrets/SLACK_TOKEN/versions/latest"

def get_slack_token(secret_client):
    response = secret_client.access_secret_version(request={"name": SECRET_NAME})
    return response.payload.data.decode("UTF-8")

def post_to_slack(token, channel, message):
    response = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {token}"},
        json={"channel": channel, "text": f"🚨 *Negative Feedback — Needs Attention:*\n{message}"}
    )
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"Slack API error: {data.get('error', 'unknown')}")

def insert_to_bigquery(bq_client, user_id, message):
    rows = [{"user_id": user_id, "message": message, "sentiment": "negative"}]
    errors = bq_client.insert_rows_json(BQ_TABLE_ID, rows)
    if errors:
        raise RuntimeError(f"BigQuery insert errors: {errors}")

@functions_framework.cloud_event
def analysis_negative(cloud_event):
    try:
        language_client = language_v1.LanguageServiceClient()
        secret_client = secretmanager.SecretManagerServiceClient()
        bq_client = bigquery.Client(project=PROJECT_ID)
    except Exception as e:
        print(f"CRITICAL: Client init failed: {e}")
        return

    try:
        # 1. Decode Pub/Sub message
        message_data = cloud_event.data["message"]["data"]
        pubsub_message = base64.b64decode(message_data).decode("utf-8")
        data = json.loads(pubsub_message)

        user_id = data.get("user_id", "unknown")
        message_text = data.get("message", "")

        # 2. Analyze sentiment
        doc = language_v1.Document(content=message_text, type_=language_v1.Document.Type.PLAIN_TEXT)
        sentiment = language_client.analyze_sentiment(request={"document": doc}).document_sentiment
        score = sentiment.score

        print(f"[NEGATIVE] User: {user_id} | Score: {score}")

        # 3. Guard — only act if negative
        if score >= -0.25:
            print(f"[NEGATIVE] Score {score} is not negative. Skipping.")
            return

        # 4. Post to Slack
        token = get_slack_token(secret_client)
        post_to_slack(token, SLACK_CHANNEL, message_text)
        print(f"[NEGATIVE] Slack notification sent to {SLACK_CHANNEL}")

        # 5. Log to BigQuery
        insert_to_bigquery(bq_client, user_id, message_text)
        print(f"[NEGATIVE] Logged to BigQuery for user: {user_id}")

    except Exception as e:
        print(f"[NEGATIVE] FUNCTION ERROR: {type(e).__name__} - {str(e)}")