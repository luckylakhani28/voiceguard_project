# VoiceGuard – AI-Powered Voice Safety & Compliance Monitoring Platform

**VoiceGuard** is an AI-powered voice interaction safety and compliance monitoring platform designed to evaluate, monitor, and audit AI-driven voice interactions. It helps identify potentially unsafe responses, policy violations, and compliance risks through automated analysis, monitoring dashboards, and simulation capabilities.

The platform classifies evaluated interactions into three outcomes: **PASS, REVIEW, and FAIL**, helping organizations improve the safety, reliability, and accountability of voice AI systems.

---

## 1. Problem Statement

With the growing adoption of AI-powered voice assistants and automated voice systems, ensuring that voice interactions remain safe, compliant, and reliable has become increasingly challenging.

AI voice systems may generate inappropriate responses, violate predefined policies, expose sensitive information, or produce outputs that do not satisfy organizational safety requirements.

Traditional manual monitoring is time-consuming, difficult to scale, and may fail to identify risks consistently.

VoiceGuard addresses this challenge by providing a centralized platform to analyze voice interaction transcripts, evaluate them against predefined safety policies, classify potential violations, and monitor system activity through dashboards and audit capabilities.

## 2. Project Objectives

- Automate the evaluation of AI voice interaction transcripts.
- Identify potential safety and policy compliance violations.
- Classify interaction results as PASS, REVIEW, or FAIL.
- Provide centralized monitoring through an interactive dashboard.
- Support simulation of voice interaction scenarios.
- Maintain audit records for investigation and accountability.
- Help developers and organizations understand and improve voice AI safety.

## 3. Key Features

### 3.1 Automated Safety Auditing
Analyzes submitted conversation transcripts and evaluates them against predefined safety and compliance rules.

### 3.2 PASS / REVIEW / FAIL Classification
Categorizes evaluated interactions into three outcomes:

- **PASS:** No relevant policy violation identified.
- **REVIEW:** Requires additional human inspection or verification.
- **FAIL:** A policy violation or critical issue has been identified.

### 3.3 Monitoring Dashboard
Provides a centralized interface to view system summaries, monitoring information, and relevant safety metrics.

### 3.4 Live Call Monitoring
Provides capabilities to monitor simulated voice interaction sessions, inspect session activity, and observe interaction events.

### 3.5 Simulation Engine
Allows users to simulate voice interaction scenarios and observe how the platform handles them.

### 3.6 Policy Management
Provides access to predefined safety policies used during interaction evaluation.

### 3.7 Audit and Compliance Records
Supports the storage and inspection of audit information, enabling investigation and accountability.

### 3.8 Benchmarking and Metrics
Provides system metrics and benchmarking information to help understand monitoring and evaluation performance.

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| API Communication | REST APIs, JSON |
| Server | Uvicorn |
| Containerization | Docker |
| Deployment | Render |
| Testing | Python testing tools |
| Configuration | Environment variables |

---

## 5. System Architecture

VoiceGuard follows a modular architecture in which the frontend communicates with the backend through REST API endpoints.

### Architecture Flow

1. **User Interface:** Users access the dashboard through a web browser.
2. **API Layer:** The frontend sends requests to the FastAPI backend.
3. **Authentication and Authorization:** The backend validates API keys and request permissions.
4. **Safety Evaluation:** Submitted transcript information is processed by the auditing logic.
5. **Policy Evaluation:** Interaction information is evaluated against predefined policies.
6. **Classification:** The system produces PASS, REVIEW, or FAIL outcomes.
7. **Data and Audit Layer:** Relevant results and audit information are stored and made available to authorized operations.
8. **Dashboard:** The frontend displays monitoring information and system summaries.

### High-Level Architecture

```text
              USER
                |
                v
        WEB APPLICATION
         HTML / CSS / JS
                |
                v
          REST API LAYER
             FastAPI
                |
                v
       AUTHENTICATION LAYER
          API KEY CHECK
                |
                v
       SAFETY EVALUATION
                |
                v
        POLICY EVALUATION
                |
                v
       RESULT CLASSIFICATION
          /      |      \
        PASS   REVIEW   FAIL
          \      |      /
                |
                v
        AUDIT / DATA LAYER
                |
                v
       MONITORING DASHBOARD
```

---

## 6. Project Workflow

### Step 1: Interaction Input
The platform receives conversation transcript information or supported platform events.

### Step 2: Request Validation
The backend validates incoming requests and checks the required authentication credentials.

### Step 3: Safety Analysis
The submitted information is processed by the platform's safety auditing logic.

### Step 4: Policy Evaluation
The interaction is checked against the configured safety and compliance policies.

### Step 5: Decision Generation
The system generates one of three results:

- PASS
- REVIEW
- FAIL

### Step 6: Monitoring and Auditing
Relevant information is made available through the monitoring and authorized audit interfaces.

### Step 7: Dashboard Visualization
Users can inspect system summaries, metrics, monitoring information, and simulation activity.

---

## 7. Project Structure

```text
voiceguard/
│
├── src/
│   └── voiceguard/
│       ├── api.py
│       └── [Other backend modules]
│
├── web/
│   ├── index.html
│   ├── app.js
│   └── [Frontend assets]
│
├── configs/
│
├── data/
│
├── tests/
│
├── scripts/
│   └── start.py
│
├── Dockerfile
├── docker-compose.yaml
├── README.md
└── requirements.txt
```

*Note: The structure above is representative. Keep the actual filenames and modules in your repository when updating this section.*

---

## 8. Installation and Setup

### Prerequisites

- Python installed
- Git installed
- Docker (optional)
- A code editor such as Visual Studio Code

### Step 1: Clone the Repository

```bash
git clone https://github.com/luckylakhani28/voiceguard_project.git
```

### Step 2: Navigate to the Project

```bash
cd voiceguard_project
```

If the application is inside a nested `voiceguard` directory:

```bash
cd voiceguard
```

### Step 3: Create a Virtual Environment

```bash
python -m venv venv
```

Activate it on Windows:

```bash
venv\Scripts\activate
```

### Step 4: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 5: Configure Environment Variables

Configure the required environment variables according to your deployment requirements.

```env
VOICEGUARD_API_KEY=your_admin_api_key
VOICEGUARD_EVENT_API_KEY=your_event_api_key
VOICEGUARD_DEMO_MODE=true
```

Do not commit real API keys or secrets to GitHub.

### Step 6: Start the Application

```bash
python scripts/start.py
```

Open the application in your browser:

```text
http://127.0.0.1:8000
```

API documentation:

```text
http://127.0.0.1:8000/docs
```

---

## 9. Docker Setup

VoiceGuard can also be run using Docker.

Build the Docker image:

```bash
docker build -t voiceguard .
```

Run the container:

```bash
docker run -p 8000:8000 \
  -e VOICEGUARD_API_KEY=your_admin_api_key \
  -e VOICEGUARD_EVENT_API_KEY=your_event_api_key \
  voiceguard
```

Open:

```text
http://localhost:8000
```

---

## 10. Deployment

VoiceGuard is deployed using Render with Docker-based deployment.

**Live Application:**  
https://voiceguard-project.onrender.com

Deployment workflow:

1. Push the latest project changes to GitHub.
2. Connect the GitHub repository to Render.
3. Configure the required environment variables.
4. Configure the Docker deployment.
5. Deploy the application.
6. Verify the deployment using the live application URL.

### Public Demo Configuration

The application supports a public demo mode through:

```env
VOICEGUARD_DEMO_MODE=true
```

Selected dashboard, policy, and simulation features can be accessed without an admin API key in this mode. Sensitive administrative operations, such as audit access and exports, remain protected.

Use synthetic demonstration data and never expose real customer transcripts or confidential information through a public demo.

---

## 11. Security Considerations

- API-key-based request authorization.
- Separate authorization for protected event and administrative operations.
- Origin and host validation.
- Rate limiting for selected public demo operations.
- Administrative audit and export functionality remains protected.
- Environment variables are used for sensitive configuration.

**Important:** Public demo mode is intended for demonstration purposes. It should not be treated as a complete production authentication system. Production deployments require appropriate user authentication, authorization, HTTPS, rate limiting, and operational security controls.

---

## 12. Future Enhancements

- Real-time speech-to-text integration.
- Integration with external voice AI providers.
- Advanced machine-learning-based safety classification.
- Role-based access control.
- Multi-user authentication and organization management.
- Advanced analytics and compliance reporting.
- Real-time alerts for critical policy violations.
- Scalable event-processing architecture.
- Expanded evaluation benchmarks.

---

## 13. Learning Outcomes

Developing VoiceGuard provides practical experience with:

- Building backend services using Python and FastAPI.
- Designing REST API-based applications.
- Connecting frontend applications with backend services.
- Implementing API-key-based authorization.
- Working with modular application architecture.
- Designing safety evaluation and policy workflows.
- Containerizing applications using Docker.
- Deploying applications using Render.
- Understanding monitoring, auditing, and compliance requirements.

---

## 14. Conclusion

VoiceGuard aims to make AI-powered voice interactions safer, more transparent, and easier to monitor. By combining automated safety evaluation, policy-based classification, monitoring dashboards, simulation capabilities, and audit functionality, the platform provides a foundation for improving the reliability and accountability of voice AI systems.

**Built to make voice AI safer, more reliable, and accountable.**

---

## Author

**Lucky Lakhani**

GitHub: https://github.com/luckylakhani28

Project: VoiceGuard
