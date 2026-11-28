"""QLoRA fine-tuning script for Qwen2.5-3B-Instruct on FSTEC Order 117 (GPU required)."""
import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="unsloth/Qwen2.5-3B-Instruct-bnb-4bit")
    parser.add_argument("--train-file", default="training/fstec117_train.jsonl")
    parser.add_argument("--val-file", default="training/fstec117_val.jsonl")
    parser.add_argument("--output-dir", default="training/outputs/fstec-qwen25-3b-lora")
    parser.add_argument("--gguf-dir", default="training/outputs/fstec-qwen25-3b-gguf")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--max-seq-len", type=int, default=2048)
    args = parser.parse_args()

    from datasets import load_dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel
    from unsloth.chat_templates import get_chat_template

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=args.max_seq_len,
        dtype=None,
        load_in_4bit=True,
    )
    tokenizer = get_chat_template(tokenizer, chat_template="qwen-2.5")

    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_alpha=32,
        lora_dropout=0.0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    dataset = load_dataset("json", data_files={"train": args.train_file, "validation": args.val_file})

    def format_batch(batch):
        texts = [
            tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=False)
            for msgs in batch["messages"]
        ]
        return {"text": texts}

    formatted = dataset.map(format_batch, batched=True, remove_columns=dataset["train"].column_names)

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=formatted["train"],
        eval_dataset=formatted["validation"],
        dataset_text_field="text",
        max_seq_length=args.max_seq_len,
        packing=False,
        args=SFTConfig(
            output_dir=args.output_dir,
            per_device_train_batch_size=args.batch_size,
            gradient_accumulation_steps=args.grad_accum,
            warmup_steps=10,
            num_train_epochs=args.epochs,
            learning_rate=args.lr,
            logging_steps=10,
            eval_strategy="epoch",
            save_strategy="epoch",
            optim="adamw_8bit",
            weight_decay=0.01,
            lr_scheduler_type="cosine",
            seed=42,
            report_to="none",
        ),
    )

    trainer.train()

    FastLanguageModel.for_inference(model)
    sample_prompt = [
        {"role": "system", "content": "Ты локальный аудитор документации по Приказу ФСТЭК № 117. Возвращай строго валидный JSON по схеме findings."},
        {"role": "user", "content": '{"приказ":{"Н1":"Бесконтрольная установка обновлений не допускается."},"файлы":{"Д1":"Обновления ставятся автоматически без тестирования."},"вопрос":"Разбор документа"}'},
    ]
    inputs = tokenizer.apply_chat_template(sample_prompt, tokenize=True, add_generation_prompt=True, return_tensors="pt").to("cuda")
    outputs = model.generate(input_ids=inputs, max_new_tokens=320, do_sample=False)
    print("=== SAMPLE OUTPUT ===")
    print(tokenizer.decode(outputs[0][inputs.shape[-1]:], skip_special_tokens=True))

    Path(args.gguf_dir).mkdir(parents=True, exist_ok=True)
    model.save_pretrained_gguf(args.gguf_dir, tokenizer, quantization_method="q4_k_m")
    print(f"GGUF exported to: {args.gguf_dir}")


if __name__ == "__main__":
    main()
