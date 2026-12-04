# Spec Delta

## Purpose
Remind users about open tasks shortly before they are due, so that no deadline passes unnoticed.

## ADDED Requirements

### Requirement: Due-soon reminder
The system SHALL send one reminder for each open task that is due within the next 24 hours.

#### Scenario: Task due tomorrow
- **WHEN** an open task is due in 20 hours and no reminder was sent for it
- **THEN** the system sends one reminder to the task owner

### Requirement: Reminder opt-out
The system MUST NOT send a reminder for a task whose owner turned reminders off for that task.

#### Scenario: Reminders turned off
- **WHEN** the owner turned reminders off for a task due in 2 hours
- **THEN** the system sends no reminder for that task
