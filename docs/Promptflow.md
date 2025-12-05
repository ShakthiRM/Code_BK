# PromptFlow with APIM Architecture

  

## What is APIM?

  

**Azure API Management (APIM)** is an API gateway that sits between your backend services and clients. It acts as a single entry point for all API requests, handling:

  

- **Request routing** to backend services

- **Authentication & authorization** (Managed Identity)

- **Rate limiting & throttling** (quota management)

- **Retry logic** (automatic failure recovery)

- **Monitoring & analytics** (request/response tracking)

  

## Why APIM is Important?

  

| Aspect | Benefit |

|--------|---------|

| **Security** | Managed Identity eliminates API key exposure in code |

| **Reliability** | Automatic retry with exponential backoff handles transient failures |

| **Fair Usage** | Rate limiting & token throttling prevent resource exhaustion |

| **Load Distribution** | Routes requests across multiple regions for better availability |

| **Observability** | Centralized logging and metrics for all API calls |

| **Control** | Single policy configuration for all backend services |

  

---

  

## PromptFlow → APIM Flow

  

:::mermaid

graph LR

    A["🌐 Frontend<br/>Client"] -->|"HTTP POST<br/>JSON Body"| B["⚙️ Azure<br/>Function<br/>Backend"]

    B -->|"APIM Endpoint<br/>+ Subscription Key<br/>POST /openai/chat/completions"| C["🛡️ APIM<br/>Gateway"]

    C -->|"Managed Identity<br/>Bearer Token<br/>No Key Exposure"| D["🚀 Azure OpenAI<br/>NCUS/EastUS/SWC"]

    D -->|"LLM Response<br/>+ Token Metadata"| C

    C -->|"Response<br/>+ Region Headers"| B

    B -->|"JSON Response<br/>Status 200"| A

    style A fill:#e3f2fd,stroke:#0078d4,stroke-width:3px

    style B fill:#fff3e0,stroke:#ff8c00,stroke-width:3px

    style C fill:#fce4ec,stroke:#e91e63,stroke-width:3px

    style D fill:#fff9c4,stroke:#fbc02d,stroke-width:3px

:::

  

---

  

## APIM Implementation Details

  

