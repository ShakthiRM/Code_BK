# PromptFlow with API Management

|S.No| Table of Contents |
|--|--|
| 1 | What is APIM |
| 2 | Why APIM is important |
| 3 |  Promptflow before APIM flow |
| 4 | Promptflow after APIM flow |



## What is APIM?

**Azure API Management (APIM)** is an API gateway that sits between your backend services and clients. It acts as a single entry point for all API requests, handling:


- **Request routing** to backend services

- **Authentication & authorization** (Managed Identity)

- **Rate limiting & throttling** (quota management)

- **Retry logic** (automatic failure recovery)

- **Monitoring & analytics** (request/response tracking)


## Why APIM is Important?

| **Aspect** | **Benefit** |
|--|--|
| **Security** | Managed Identity eliminates API key exposure in code |
| **Reliability** | Automatic retry with exponential backoff handles transient failures |
| **Fair Usage** | Rate limiting & token throttling prevent resource exhaustion |
| **Load Distribution** | Routes requests across multiple regions for better availability |
| **Observability** | Centralized logging and metrics for all API calls |
| **Control** | Single policy configuration for all backend services |

---

## PromptFlow → Before APIM Flow
  
:::mermaid

graph LR

    A[" Web<br/>App"] -->|"HTTP POST"| B[" Azure<br/>Function"]

    B -->|"Managed Identity"| D[" Azure OpenAI"]

    D -->|"Response"| B

    B -->|"Response"| A

    style A fill:#e3f2fd,stroke:#0078d4,stroke-width:3px

    style B fill:#fff3e0,stroke:#ff8c00,stroke-width:3px

    style D fill:#fff9c4,stroke:#fbc02d,stroke-width:3px

:::
## PromptFlow → After APIM Flow

  


:::mermaid
graph LR
    A[" Web<br/>App"] -->|"APIM Endpoint<br/>+ Managed Identity<br/>POST chat/completions<br/>POST Text Embeddings"| C[" APIM<br/>Gateway<br/>Throttling<br/>Retry"]
    
    C -->|"HTTP POST"| B[" Azure<br/>Function"]
    
    B -->|"Managed Identity<br/>"| D[" Azure OpenAI"]
    
    D -->|"Response<br/>"| B
    
    B -->|"Response"| C
    
    C -->|"Response"| A
    
    style A fill:#e3f2fd,stroke:#0078d4,stroke-width:3px
    style B fill:#fff3e0,stroke:#ff8c00,stroke-width:3px
    style C fill:#fce4ec,stroke:#e91e63,stroke-width:3px
    style D fill:#fff9c4,stroke:#fbc02d,stroke-width:3px
:::


  

