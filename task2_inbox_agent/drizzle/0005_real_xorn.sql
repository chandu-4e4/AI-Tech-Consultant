CREATE TABLE `review_grades` (
	`feedback_id` text PRIMARY KEY NOT NULL,
	`accuracy` integer NOT NULL,
	`tone` integer NOT NULL,
	`model` text NOT NULL,
	`prompt_version` text NOT NULL,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	FOREIGN KEY (`feedback_id`) REFERENCES `draft_feedback`(`id`) ON UPDATE no action ON DELETE no action
);
