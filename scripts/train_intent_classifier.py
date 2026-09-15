#!/usr/bin/env python3
"""
Intent Classifier Training Script

Run this script to:
1. Export training data from audit_log
2. Train the TF-IDF + LogisticRegression model
3. Save the model to data/models/

Usage:
    python scripts/train_intent_classifier.py [--export-only] [--train-only]

Requirements:
    - scikit-learn (pip install scikit-learn)
    - At least 50 query/intent pairs in audit_log
"""

import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent / "agent" / "src"))

from eaip.db.database import SessionLocal
from eaip.core.finetuned_classifier import (
    export_training_data,
    train_model,
    get_model_status,
    TRAINING_DATA_PATH,
    MODEL_PATH,
)


def main():
    parser = argparse.ArgumentParser(description="Train intent classifier model")
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Only export training data, don't train",
    )
    parser.add_argument(
        "--train-only",
        action="store_true",
        help="Only train (skip export, use existing data)",
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=50,
        help="Minimum samples required for training (default: 50)",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("Phase 8: Intent Classifier Training")
    print("=" * 60)

    # Step 1: Export training data
    if not args.train_only:
        print("\n[1/2] Exporting training data from audit_log...")
        db = SessionLocal()
        try:
            count = export_training_data(db)
            print(f"      Exported {count} query/intent pairs")
            print(f"      Output: {TRAINING_DATA_PATH}")
        finally:
            db.close()

        if count == 0:
            print("\n[!] No training data found in audit_log.")
            print("    Start using the system to generate training data.")
            return 1

        if args.export_only:
            print("\n[Done] Export complete (--export-only specified)")
            return 0

    # Step 2: Train model
    print("\n[2/2] Training model...")
    success = train_model(min_samples=args.min_samples)

    if success:
        status = get_model_status()
        print(f"\n[Done] Model trained successfully!")
        print(f"       Accuracy: {status.get('accuracy', 0):.2%}")
        print(f"       Samples: {status.get('sample_count', 0)}")
        print(f"       Output: {MODEL_PATH}")
        return 0
    else:
        print("\n[!] Training failed. Check logs for details.")
        print(f"    Minimum samples required: {args.min_samples}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
