import boto3
import json
import time
from datetime import datetime, timedelta

# AWS Services Initialization
dynamodb = boto3.client('dynamodb')
s3 = boto3.client('s3')

# DynamoDB Table Names
USER_STATE_TABLE = "UserQuestionState"
USER_FEEDBACK_TABLE = "UserFeedback"

# S3 Details
INTERACTIONS_DATASET_S3_BUCKET = "realtimerecommendation"
INTERACTIONS_DATASET_S3_KEY = "updated_interactions_with_profiles_and_scores.csv"

# Calculate the next review date based on feedback
def calculate_next_review_date(feedback):
    if feedback.lower() == "correct":
        return datetime.now() + timedelta(days=7)
    elif feedback.lower() == "incorrect":
        return datetime.now() + timedelta(days=2)
    elif feedback.lower() == "skipped":
        return datetime.now() + timedelta(days=1)
    else:
        return datetime.now() + timedelta(days=1)

# Enrich feedback and append to interactions dataset
def enrich_and_append_feedback(user_id, item_id, feedback, timestamp, difficulty, tags, user_profile):
    try:
        # Read the existing interactions dataset from S3
        response = s3.get_object(Bucket=INTERACTIONS_DATASET_S3_BUCKET, Key=INTERACTIONS_DATASET_S3_KEY)
        existing_data = response['Body'].read().decode('utf-8')

        # Prepare the new row to append
        next_review_due = calculate_next_review_date(feedback)
        enriched_row = (
            f"{user_id},{item_id},{feedback},{timestamp},{difficulty},\"{tags}\",{user_profile},"
            f"{1 if feedback == 'correct' else -1 if feedback == 'incorrect' else 0},{next_review_due.strftime('%Y-%m-%d')}\n"
        )

        # Append the new row in-memory
        updated_data = existing_data + enriched_row

        # Write the updated dataset back to S3
        s3.put_object(
            Bucket=INTERACTIONS_DATASET_S3_BUCKET,
            Key=INTERACTIONS_DATASET_S3_KEY,
            Body=updated_data
        )

        print(f"Successfully appended interaction for user_id: {user_id}, item_id: {item_id}")
    except Exception as e:
        print(f"Error appending interaction to S3: {e}")
        raise

# Unified Lambda handler
def lambda_handler(event, context):
    print("Received event:", json.dumps(event, indent=2))

    # Fetch user_id and feedback from the event
    user_id = event.get('user_id')
    feedback = event.get('feedback')

    if not user_id or not feedback:
        return {
            "statusCode": 400,
            "body": json.dumps({"message": "Missing user_id or feedback in request"})
        }

    # Fetch the user's current question from DynamoDB
    try:
        user_state_response = dynamodb.get_item(
            TableName=USER_STATE_TABLE,
            Key={'user_id': {'S': user_id}}
        )

        if 'Item' not in user_state_response:
            return {
                "statusCode": 404,
                "body": json.dumps({"message": f"No state found for user_id: {user_id}"})
            }

        user_state = user_state_response['Item']
        current_question = user_state.get('current_question', {}).get('S')
        interaction_history = user_state.get('interaction_history', {}).get('L', [])
    except Exception as e:
        print(f"Error fetching user state: {e}")
        return {"statusCode": 500, "body": json.dumps({"message": "Error fetching user state."})}

    # Store feedback in the UserFeedback table
    try:
        timestamp = int(time.time())
        dynamodb.put_item(
            TableName=USER_FEEDBACK_TABLE,
            Item={
                "user_id": {"S": user_id},
                "question_id": {"S": current_question},
                "feedback": {"S": feedback},
                "timestamp": {"N": str(timestamp)}
            }
        )
        print(f"Feedback recorded in UserFeedback table for user {user_id}")
    except Exception as e:
        print(f"Error storing feedback in UserFeedback table: {e}")
        return {"statusCode": 500, "body": json.dumps({"message": "Error storing feedback."})}

    # Update the next review date based on the feedback
    next_review_due = calculate_next_review_date(feedback)

    # Append the new interaction to the interaction history
    new_interaction = {
        "M": {
            "question_id": {"S": current_question},
            "feedback": {"S": feedback},
            "timestamp": {"S": datetime.now().strftime('%Y-%m-%d %H:%M:%S')},
            "next_review_due": {"S": next_review_due.strftime('%Y-%m-%d')}
        }
    }
    interaction_history.append(new_interaction)

    # Update the UserQuestionState table with new feedback and review date
    try:
        dynamodb.put_item(
            TableName=USER_STATE_TABLE,
            Item={
                "user_id": {"S": user_id},
                "current_question": {"S": current_question},
                "next_review_due": {"S": next_review_due.strftime('%Y-%m-%d')},
                "last_feedback": {"S": feedback},
                "interaction_history": {"L": interaction_history}
            }
        )
        print(f"User state updated for user {user_id}")
    except Exception as e:
        print(f"Error updating UserQuestionState table: {e}")
        return {"statusCode": 500, "body": json.dumps({"message": "Error updating user state."})}

    # Enrich and append the interaction to the interactions dataset
    try:
        # Simulated metadata and profile enrichment for the demo
        difficulty = "medium"  # Example: Fetch this from metadata
        tags = "example_tag"   # Example: Fetch this from metadata
        user_profile = "beginner"  # Example: Fetch this based on user history

        enrich_and_append_feedback(user_id, current_question, feedback, timestamp, difficulty, tags, user_profile)
    except Exception as e:
        print(f"Error enriching feedback: {e}")
        return {"statusCode": 500, "body": json.dumps({"message": "Failed to enrich feedback."})}

    # Return successful response
    return {
        "statusCode": 200,
        "body": json.dumps({
            "message": f"Feedback '{feedback}' stored and enriched successfully for user {user_id}",
            "next_review_due": next_review_due.strftime('%Y-%m-%d')
        })
    }
