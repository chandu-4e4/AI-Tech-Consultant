CREATE TABLE `deliveries` (
	`id` text PRIMARY KEY NOT NULL,
	`email_id` text NOT NULL,
	`draft_id` text NOT NULL,
	`category` text NOT NULL,
	`mode` text NOT NULL,
	`state` text NOT NULL,
	`actor` text NOT NULL,
	`automatic` integer DEFAULT false NOT NULL,
	`attempts` integer DEFAULT 0 NOT NULL,
	`receipt` text,
	`detail` text,
	`created_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	`updated_at` text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')) NOT NULL,
	FOREIGN KEY (`email_id`) REFERENCES `emails`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`draft_id`) REFERENCES `drafts`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE UNIQUE INDEX `delivery_once` ON `deliveries` (`draft_id`,`mode`);--> statement-breakpoint
CREATE UNIQUE INDEX `unique_receipt` ON `deliveries` (`receipt`);--> statement-breakpoint
ALTER TABLE `category_autonomy` ADD `revision` integer DEFAULT 0 NOT NULL;--> statement-breakpoint
ALTER TABLE `category_autonomy` ADD `stopped` integer DEFAULT false NOT NULL;