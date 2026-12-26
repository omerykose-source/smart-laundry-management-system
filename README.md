# Smart Laundry Management System

A Python and Streamlit application that simulates the management of a shared dormitory laundry room: conflict-free reservations, fair-use limits, automatic waiting queues, and peak-hour prediction that recommends quieter time slots.

All data in this repository is synthetic. The demo users and their associated records are fictional and were generated using AI; they do not represent real people. Time is driven by a simulated clock, so every run is reproducible.

## Problem and objective

Shared laundry rooms tend to have three problems:

- **Evening congestion:** most residents want a machine at the same time.
- **No-shows:** reserved machines stand idle when nobody arrives.
- **Unequal access:** a few people can use most of the capacity.

The objective is to enforce transparent booking rules, hand unused machines to the next person in line, and use historical demand patterns to steer users towards quieter hours.

## Features

**For students**

- Live status of every washer and dryer: Available, Reserved, In Use or Under Maintenance
- Booking form that only offers free time slots, plus manual entry validated by the same rules
- Separate first-come-first-served queues for washers and dryers, with estimated waiting times
- Ranked recommendations for quiet slots that can actually be booked
- In-app notifications for confirmations, finished cycles, no-shows and queue assignments

**For administrators**

- Overview of machines, reservations, queues and key indicators
- Maintenance mode, which cancels a machine's upcoming bookings and notifies the affected students
- Adjustable weekly limits and cancellation of any scheduled booking
- Analytics for utilization, waiting times, no-shows, fairness (Jain's index), demand forecasts and model comparison

**Across the application**

- Turkish (default) and English interface
- Simulated clock that can be advanced by 5, 10 or 30 minutes, with an event log
- One-click demo scenario and reset to the original data
- State saved after every action and checked for consistency at startup

### Default rules

| Rule | Default |
|---|---|
| Weekly limit per student | 3 washer uses and 3 dryer uses |
| Open bookings per student | 1 per appliance type |
| No-show cancellation | 10 minutes after the start time |
| Booking horizon | 7 days |
| Opening hours | 07:00–24:00; the cycle and its start window must fit |

No-shows and late cancellations count towards the weekly limit.

## Architecture

The interface contains no business rules. Every action goes through one facade, `LaundrySystem`, which coordinates the domain classes and saves the result.

```text
Streamlit interface (app.py, ui/)
        |
LaundrySystem (facade)
        |-- SimulationClock       one shared, minute-precision clock
        |-- ReservationManager    validation, conflicts, life cycle, no-shows
        |-- QueueManager          first-come-first-served allocation
        |-- FairAccessPolicy      weekly and open-booking limits
        |-- PeakHourPredictor     model evaluation, selection and forecast
        |-- SlotRecommender       ranks bookable slots by predicted crowding
        |-- ReportGenerator       pandas tables for the dashboards
        |-- NotificationCenter    user messages
        `-- DataStorage           the only class that reads and writes app state
                |
        JSON and CSV files (data/)
```

Design decisions worth noting:

- **Reservations are the source of truth.** Machine status is derived from them, so the two cannot drift apart.
- **Time advances one minute at a time.** A 30-minute jump gives the same result as thirty 1-minute jumps.
- **Files are replaced atomically**, so an interrupted save does not leave a half-written file.
- **Machines and users are polymorphic.** Washers and dryers calculate cycle durations differently, and permissions come from the user class.

### Project structure

```text
app.py               Streamlit entry point
laundry/             Domain logic, prediction, reports and storage
ui/                  Pages, charts, state handling and translations
data/seed/           Synthetic demo data (version controlled)
scripts/             Command-line demos and the dataset generator
tests/               Automated test suite
.streamlit/          Theme and app configuration
```

## Data and prediction

### Data source

The application does not collect data. It contacts no websites, external APIs or laundry hardware, and needs no API keys or credentials.

`laundry/history_generator.py` creates the historical dataset: 2,380 hourly occupancy records covering 10 weeks, for 4 washers and 3 dryers. It combines assumed hourly and weekday demand profiles, a small upward trend and random variation, using a fixed seed (42).

On first launch, the files in `data/seed/` are copied to `data/`, where the app keeps its live state. The live files are ignored by Git.

### Prediction and recommendations

Two models estimate occupancy by appliance type, weekday and hour. They are trained on the first 8 weeks and tested on the last 2:

| Model | MAE (percentage points) | Crowding level correct | Busy hours detected |
|---|---:|---:|---:|
| Recency-weighted average (selected) | 10.07 | 80.5% | 57.6% |
| Random forest (scikit-learn) | 10.03 | 78.4% | 46.5% |

The random forest must improve the mean absolute error by at least 0.5 points to replace the simpler baseline. It improved it by only 0.04, so the application **uses the weighted average**. The selected model is then retrained on all 10 weeks.

The recommender collects the free slots the student is allowed to book, averages the predicted occupancy over each cycle, and ranks them by crowding level and then by start time.

These results describe synthetic data. They are not evidence of accuracy in a real laundry room.

## Technology stack

| Purpose | Technology |
|---|---|
| Language | Python |
| Interface | Streamlit |
| Charts | Plotly |
| Data processing | pandas, NumPy |
| Machine learning | scikit-learn |
| Storage | JSON and CSV files |
| Testing | `unittest`, Streamlit `AppTest` |

## Installation

Use Python 3.13 or 3.14. The project was tested on Windows with both; earlier Python versions and other platforms have not been tested.

```bash
git clone https://github.com/omerykose-source/smart-laundry-management-system.git
cd smart-laundry-management-system
python -m venv .venv
```

Activate the environment:

```bash
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

Install the dependencies:

```bash
python -m pip install -r requirements.txt
```

## Usage

```bash
python -m streamlit run app.py --server.address localhost
```

Open <http://localhost:8501>. The sidebar lets you:

1. Switch the language between Turkish and English.
2. Choose a demo account: eight students and one administrator.
3. Advance the simulated clock.
4. Load the demo scenario or reset the data.

Optional command-line demos, run from the project root:

```bash
python -m scripts.demo_step4            # Reservations, no-shows and queues
python -m scripts.demo_step5            # Prediction, recommendations and reports
python -m scripts.oop_demo              # Class hierarchy and polymorphism
python -m scripts.generate_sample_data  # Recreate the synthetic dataset
```

## Testing

```bash
python -m unittest discover -s tests
```

The suite contains 259 tests. They cover the domain rules, storage and recovery, prediction, reports, translations, and complete workflows through the real interface using Streamlit's headless `AppTest`. Tests use temporary folders and do not change the live data.

`missing ScriptRunContext` warnings are expected when Streamlit code runs outside its server.

## Limitations

- **No authentication.** Accounts are chosen from a list and administrator pages are open to anyone who can reach the app. It is a local demonstration and should not be exposed to a public network.
- **Simulation only.** It is not connected to real machines or a real-time clock.
- **Synthetic training data.** Predictions would need real usage data and new validation before practical use.
- **File-based storage.** It suits a single server process, not concurrent deployments.
- **Estimated waiting times** assume that every student starts on time.

## Project background and contribution

This project was submitted as a three-person academic group project for an Advanced Programming course.

I independently designed and implemented the entire software system, including its architecture, algorithms, machine learning models, user interface and tests.
