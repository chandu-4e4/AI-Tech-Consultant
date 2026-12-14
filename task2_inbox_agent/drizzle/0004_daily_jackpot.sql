CREATE TABLE `feedback_extractions` (
	`feedback_id` text PRIMARY KEY NOT NULL,
	`context` text NOT NULL,
	`state` text NOT NULL,
	`attempt` integer NOT NULL,
	`deadline` integer NOT NULL,
	`outcome` text,
	FOREIGN KEY (`feedback_id`) REFERENCES `draft_feedback`(`id`) ON UPDATE no action ON DELETE no action
);
