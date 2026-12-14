CREATE TABLE `extraction_history` (
	`id` text PRIMARY KEY NOT NULL,
	`feedback_id` text NOT NULL,
	`attempt` integer NOT NULL,
	`state` text NOT NULL,
	`outcome` text,
	`extractor` text,
	`action` text NOT NULL,
	`reviewer` text,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	FOREIGN KEY (`feedback_id`) REFERENCES `draft_feedback`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `extraction_history_feedback` ON `extraction_history` (`feedback_id`,`attempt`);--> statement-breakpoint
ALTER TABLE `feedback_extractions` ADD `extractor` text;