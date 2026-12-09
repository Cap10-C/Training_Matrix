# Skill & Training Matrix

A lightweight, self-hosted web application designed as a single source of truth for tracking technical competency, managing skill targets, identifying training gaps, and generating presentation-ready readiness reports for engineering and technical teams.

## Key Features

* **Interactive Skill & Competency Matrix:**
  * Organized by discipline and tier (*Common*, *Controls Level 1 & 2*, *Mechanical Level 1 & 2*).
  * Collapsible sub-division groupings displaying team averages at a glance, expandable to view or edit individual topic scores on a `0–4` competency scale.
  * Visual gap indicators highlighting skills currently below target levels.
* **Role-Based Access Control (RBAC):**
  * **Admin:** Full user management, topic administration, CSV seed import/export, and database backup tools.
  * **Supervisor:** Target management, team score updates, and historical snapshot recording.
  * **Technician:** Self-service view of personal matrix scores, individual progress trends, and active skill gaps.
  * **Viewer (HR / Executive):** Read-only visibility across organizational analytics and reports.
* **Heat Map, Gap Ranking & Multi-Year Analytics:**
  * Interactive 5-year historical trend charts tracking average competency scores and target readiness percentages.
  * Automated heat bands (*Strong*, *Moderate*, *Priority Gap*) and top global training gap rankings.
  * Individual technician progress profiles with historical growth charts and recent update logs.
* **Executive Presentation Report (`/export-report`):**
  * Standalone, print-optimized report page aggregating organization trends, department breakdowns, priority focus topics, individual technician charts, and full matrix tables for instant PDF export or presentation capture.
* **Complete Audit Trail & Data Portability:**
  * Every score update is automatically logged with timestamps, user attribution, standardized update reasons, and notes.
  * Built-in CSV export/import and one-click SQLite database backups.

## Tech Stack

* **Backend:** Python, Flask, SQLite
* **Frontend:** HTML5, Tailwind CSS, Chart.js
* **Deployment:** Standalone local/LAN server (no external cloud dependencies or licensing required)

## Quick Start (Local / Office Network)

1. **Install Dependencies:**
   ```bash
   pip install flask werkzeug
