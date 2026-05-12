import json
from google.cloud import pubsub_v1
from google.cloud import language_v1
from flask import jsonify
import functions_framework

PROJECT_ID = 'feedback-topic'
TOPIC_ID = 'feedback-topic'

publisher = pubsub_v1.PublisherClient()
language_client = language_v1.LanguageServiceClient()
topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)

@functions_framework.http
def ingest_feedback(request):
    request_json = request.get_json(silent=True)
    if not request_json:
        return jsonify({"error": "No JSON payload"}), 400

    user_id = request_json.get('user_id', 'unknown')
    message_text = request_json.get('message', '')

    try:
        doc = language_v1.Document(content=message_text, type_=language_v1.Document.Type.PLAIN_TEXT)
        sentiment = language_client.analyze_sentiment(request={'document': doc}).document_sentiment
        score = sentiment.score

        print(f"Sentiment score for user {user_id}: {score}")

        if score > 0.25:
            sentiment_label = "positive"
        elif score < -0.25:
            sentiment_label = "negative"
        else:
            print(f"Neutral message from {user_id}, skipping.")
            return jsonify({"status": "skipped", "reason": "neutral sentiment"}), 200

        data_payload = json.dumps({"user_id": user_id, "message": message_text}).encode("utf-8")

        # ✅ Publish with sentiment attribute for subscription filtering
        future = publisher.publish(
            topic_path,
            data_payload,
            sentiment=sentiment_label   # <-- this is the filter key
        )
        message_id = future.result()

        return jsonify({"status": "success", "routed_to": sentiment_label, "message_id": message_id}), 200

    except Exception as e:
        print(f"!!! FAILED: {type(e).__name__} - {str(e)}")
        return jsonify({"error": "Internal Error", "details": str(e)}), 500