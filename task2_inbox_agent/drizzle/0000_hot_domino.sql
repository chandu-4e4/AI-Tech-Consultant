CREATE TABLE `autonomy_events` (
	`id` text PRIMARY KEY NOT NULL,
	`category` text NOT NULL,
	`event_type` text NOT NULL,
	`reason` text NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL
);
--> statement-breakpoint
CREATE TABLE `category_autonomy` (
	`category` text PRIMARY KEY NOT NULL,
	`consecutive_unchanged_count` integer DEFAULT 0 NOT NULL,
	`total_sent` integer DEFAULT 0 NOT NULL,
	`total_edited` integer DEFAULT 0 NOT NULL,
	`auto_send_enabled` integer DEFAULT false NOT NULL,
	`last_revoked_reason` text,
	`updated_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	CONSTRAINT "nonnegative_streak" CHECK("category_autonomy"."consecutive_unchanged_count" >= 0)
);
--> statement-breakpoint
CREATE TABLE `drafts` (
	`id` text PRIMARY KEY NOT NULL,
	`email_id` text NOT NULL,
	`original_draft` text NOT NULL,
	`final_sent_text` text,
	`human_action` text,
	`edit_distance_ratio` real,
	`confidence` text NOT NULL,
	`model_used` text NOT NULL,
	`prompt_version` text NOT NULL,
	`learning_ids_used_json` text DEFAULT '[]' NOT NULL,
	`audit_status` text DEFAULT 'UNAUDITED' NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	`sent_at` text,
	FOREIGN KEY (`email_id`) REFERENCES `emails`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `draft_email` ON `drafts` (`email_id`);--> statement-breakpoint
CREATE TABLE `emails` (
	`id` text PRIMARY KEY NOT NULL,
	`thread_id` text NOT NULL,
	`sender_name` text NOT NULL,
	`sender_email` text NOT NULL,
	`subject` text NOT NULL,
	`body` text NOT NULL,
	`category` text,
	`urgency` text,
	`sentiment` text,
	`status` text DEFAULT 'RECEIVED' NOT NULL,
	`kb_citations_json` text,
	`kb_gap_flagged` integer DEFAULT false NOT NULL,
	`injection_risk` integer DEFAULT false NOT NULL,
	`received_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL
);
--> statement-breakpoint
CREATE INDEX `queue_time` ON `emails` (`status`,`received_at`);--> statement-breakpoint
CREATE INDEX `email_thread` ON `emails` (`thread_id`);--> statement-breakpoint
CREATE TABLE `follow_ups` (
	`id` text PRIMARY KEY NOT NULL,
	`email_id` text NOT NULL,
	`customer_email` text NOT NULL,
	`reason` text NOT NULL,
	`due_at` text NOT NULL,
	`status` text DEFAULT 'PENDING' NOT NULL,
	FOREIGN KEY (`email_id`) REFERENCES `emails`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `follow_up_due` ON `follow_ups` (`status`,`due_at`);--> statement-breakpoint
CREATE TABLE `learning_memories` (
	`id` text PRIMARY KEY NOT NULL,
	`category` text NOT NULL,
	`source_draft_id` text NOT NULL,
	`rule_summary` text NOT NULL,
	`before_snippet` text NOT NULL,
	`after_snippet` text NOT NULL,
	`version` integer DEFAULT 1 NOT NULL,
	`is_active` integer DEFAULT true NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	`deactivated_at` text,
	FOREIGN KEY (`source_draft_id`) REFERENCES `drafts`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `llm_telemetry` (
	`id` text PRIMARY KEY NOT NULL,
	`operation` text NOT NULL,
	`model` text NOT NULL,
	`prompt_id` text NOT NULL,
	`prompt_version` text NOT NULL,
	`input_tokens` integer DEFAULT 0 NOT NULL,
	`output_tokens` integer DEFAULT 0 NOT NULL,
	`cost_usd` real DEFAULT 0 NOT NULL,
	`cost_inr` real DEFAULT 0 NOT NULL,
	`latency_ms` integer NOT NULL,
	`success` integer NOT NULL,
	`execution_mode` text NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL
);
