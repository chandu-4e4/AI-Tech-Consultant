CREATE TABLE `draft_feedback` (
	`id` text PRIMARY KEY NOT NULL,
	`draft_id` text NOT NULL,
	`email_id` text NOT NULL,
	`category` text NOT NULL,
	`action` text NOT NULL,
	`reviewer` text NOT NULL,
	`comments` text NOT NULL,
	`original_subject` text NOT NULL,
	`original_body` text NOT NULL,
	`final_subject` text,
	`final_body` text,
	`model` text NOT NULL,
	`prompt_version` text NOT NULL,
	`mode` text NOT NULL,
	`warnings` text NOT NULL,
	`memory_ids` text NOT NULL,
	`distance` real,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	FOREIGN KEY (`draft_id`) REFERENCES `drafts`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`email_id`) REFERENCES `emails`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE UNIQUE INDEX `draft_feedback_draft_id_unique` ON `draft_feedback` (`draft_id`);--> statement-breakpoint
CREATE TABLE `learning_events` (
	`id` text PRIMARY KEY NOT NULL,
	`memory_id` text NOT NULL,
	`reviewer` text NOT NULL,
	`action` text NOT NULL,
	`version` integer NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	FOREIGN KEY (`memory_id`) REFERENCES `learning_memories`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `feedback_id` text REFERENCES draft_feedback(id);--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `state` text DEFAULT 'LEGACY' NOT NULL;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `context` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `kind` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `reason` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `confidence` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `model` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `prompt_version` text;--> statement-breakpoint
ALTER TABLE `learning_memories` ADD `mode` text;