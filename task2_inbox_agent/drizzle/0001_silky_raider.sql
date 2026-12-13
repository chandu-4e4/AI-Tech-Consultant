CREATE TABLE `email_triage` (
	`email_id` text PRIMARY KEY NOT NULL,
	`owner` text,
	`expires_at` integer,
	`result_json` text,
	FOREIGN KEY (`email_id`) REFERENCES `emails`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
ALTER TABLE `llm_telemetry` ADD `cost_basis` text DEFAULT 'UNVERIFIED' NOT NULL;